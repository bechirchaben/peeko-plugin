#include "vertical-capture.hpp"

#include "peeko-view.hpp"

#include <obs-frontend-api.h>
#include <obs-module.h>
#include <plugin-support.h>
#include <graphics/vec2.h>
#include <util/platform.h>

#include <QMetaObject>
#include <QStringList>

#include <algorithm>
#include <cmath>
#include <vector>

namespace {

constexpr uint32_t kWidth = 1080;
constexpr uint32_t kHeight = 1920;
constexpr int kDefaultBufferSeconds = 180;
constexpr int kDefaultBitrateKbps = 6000;
constexpr int kMaxBufferSizeMb = 2048;

// Du plus léger au plus lourd : le premier qui démarre est gardé.
struct EncoderChoice {
	const char *id;
	const char *label;
};
constexpr EncoderChoice kEncoders[] = {
	{"obs_nvenc_h264_tex", "NVIDIA NVENC"}, {"jim_nvenc", "NVIDIA NVENC"},
	{"h264_texture_amf", "AMD AMF"},        {"obs_qsv11_v2", "Intel Quick Sync"},
	{"obs_x264", "x264 (processeur)"},
};

QString encoderLabel(const QString &id)
{
	for (const auto &choice : kEncoders)
		if (id == QLatin1String(choice.id))
			return QString::fromUtf8(choice.label);
	return id;
}

bool collectItem(obs_scene_t *, obs_sceneitem_t *item, void *param)
{
	obs_sceneitem_addref(item);
	static_cast<std::vector<obs_sceneitem_t *> *>(param)->push_back(item);
	return true;
}

} // namespace

VerticalCapture::VerticalCapture(QObject *parent) : QObject(parent) {}

VerticalCapture::~VerticalCapture()
{
	stop();
}

void VerticalCapture::setConfig(const QJsonObject &config)
{
	scenes_.clear();
	const QJsonObject scenes = config.value("scenes").toObject();
	for (auto it = scenes.begin(); it != scenes.end(); ++it) {
		const QJsonObject data = it.value().toObject();
		SceneConfig scene;
		scene.layout = data.value("layout").toString(scene.layout);
		scene.camera = data.value("camera_source").toString();
		scene.game = data.value("game_source").toString();
		scene.cameraShare = std::clamp(data.value("camera_share").toDouble(scene.cameraShare), 0.2, 0.6);
		scene.fullscreenMode = data.value("fullscreen_mode").toString(scene.fullscreenMode);
		scenes_.insert(it.key(), scene);
	}
	if (active())
		applyLayout();
}

// --- disposition ---

void VerticalCapture::clearItems()
{
	if (!scene_)
		return;
	std::vector<obs_sceneitem_t *> items;
	obs_scene_enum_items(scene_, collectItem, &items);
	for (obs_sceneitem_t *item : items) {
		obs_sceneitem_remove(item);
		obs_sceneitem_release(item);
	}
}

void VerticalCapture::place(obs_sceneitem_t *item, float y, float height, obs_bounds_type bounds)
{
	struct vec2 pos;
	vec2_set(&pos, 0.0f, y);
	struct vec2 size;
	vec2_set(&size, float(kWidth), height);
	obs_sceneitem_set_alignment(item, OBS_ALIGN_LEFT | OBS_ALIGN_TOP);
	obs_sceneitem_set_pos(item, &pos);
	obs_sceneitem_set_bounds_type(item, bounds);
	obs_sceneitem_set_bounds_alignment(item, OBS_ALIGN_CENTER);
	obs_sceneitem_set_bounds(item, &size);
	// SCALE_OUTER remplit la zone ; le surplus est coupé au lieu de déborder sur l'autre zone.
	obs_sceneitem_set_bounds_crop(item, bounds == OBS_BOUNDS_SCALE_OUTER);
}

bool VerticalCapture::addInput(const QString &name, obs_scene_t *mainScene, float y, float height)
{
	obs_source_t *source = obs_get_source_by_name(name.toUtf8().constData());
	if (!source)
		return false;
	obs_sceneitem_t *item = obs_scene_add(scene_, source);
	if (item) {
		place(item, y, height, OBS_BOUNDS_SCALE_OUTER);
		// On garde le recadrage fait par le streamer dans sa scène (webcam rognée, par exemple).
		obs_sceneitem_t *original =
			mainScene ? obs_scene_find_source_recursive(mainScene, name.toUtf8().constData()) : nullptr;
		if (original) {
			struct obs_sceneitem_crop crop;
			obs_sceneitem_get_crop(original, &crop);
			obs_sceneitem_set_crop(item, &crop);
		}
	}
	obs_source_release(source);
	return item != nullptr;
}

void VerticalCapture::addView(const QString &sceneName, bool blur, obs_bounds_type bounds)
{
	obs_data_t *settings = obs_data_create();
	obs_data_set_string(settings, "source", sceneName.toUtf8().constData());
	obs_data_set_bool(settings, "blur", blur);
	obs_source_t *view = obs_source_create_private(peeko::kViewSourceId, blur ? "Peeko fond" : "Peeko scène",
						       settings);
	obs_data_release(settings);
	if (!view)
		return;
	obs_sceneitem_t *item = obs_scene_add(scene_, view);
	if (item)
		place(item, 0.0f, float(kHeight), bounds);
	obs_source_release(view);
}

void VerticalCapture::applyLayout()
{
	if (!scene_)
		return;
	clearItems();

	obs_source_t *current = obs_frontend_get_current_scene();
	if (!current)
		return;
	const QString name = QString::fromUtf8(obs_source_get_name(current));
	const SceneConfig config = scenes_.value(name, SceneConfig());
	obs_scene_t *mainScene = obs_scene_from_source(current);

	if (config.layout == QLatin1String("ignore")) {
		// image noire
	} else if (config.layout == QLatin1String("gameplay") && !config.camera.isEmpty() && !config.game.isEmpty()) {
		const float cameraHeight = std::round(float(kHeight) * float(config.cameraShare));
		const bool cameraOk = addInput(config.camera, mainScene, 0.0f, cameraHeight);
		const bool gameOk = addInput(config.game, mainScene, cameraHeight, float(kHeight) - cameraHeight);
		if (!cameraOk || !gameOk)
			obs_log(LOG_WARNING, "vertical : source introuvable dans « %s » (caméra %s, jeu %s)",
				name.toUtf8().constData(), cameraOk ? "ok" : "absente", gameOk ? "ok" : "absente");
	} else if (config.fullscreenMode == QLatin1String("center_crop")) {
		addView(name, false, OBS_BOUNDS_SCALE_OUTER);
	} else {
		addView(name, true, OBS_BOUNDS_SCALE_OUTER);  // fond flouté qui remplit tout
		addView(name, false, OBS_BOUNDS_SCALE_INNER); // image entière au milieu
	}
	obs_source_release(current);
}

void VerticalCapture::onSceneChanged()
{
	if (active())
		applyLayout();
}

void VerticalCapture::onCollectionChanging()
{
	// Libère les sources de l'ancienne collection : OBS doit pouvoir les détruire.
	clearItems();
}

// --- démarrage / arrêt ---

bool VerticalCapture::start(const QJsonObject &params, QJsonObject &result, QString &error)
{
	if (active()) {
		result = stats();
		return true;
	}
	directory_ = params.value("directory").toString();
	if (directory_.isEmpty()) {
		error = QStringLiteral("Dossier de la capture verticale manquant");
		return false;
	}
	bufferSeconds_ = std::clamp(params.value("bufferSeconds").toInt(kDefaultBufferSeconds), 30, 600);

	struct obs_video_info ovi;
	if (!obs_get_video_info(&ovi)) {
		error = QStringLiteral("La vidéo d'OBS n'est pas initialisée");
		return false;
	}
	ovi.base_width = ovi.output_width = kWidth;
	ovi.base_height = ovi.output_height = kHeight;
	ovi.output_format = VIDEO_FORMAT_NV12; // permet l'encodage directement sur la carte graphique

	// ACTIVATE : les sources affichées sont actives (webcam allumée…) ; EPHEMERAL : jamais sauvegardé.
	canvas_ = obs_canvas_create_private("Peeko vertical", &ovi, ACTIVATE | EPHEMERAL);
	if (!canvas_ || !obs_canvas_has_video(canvas_)) {
		error = QStringLiteral("Impossible de créer le canevas vertical");
		teardown();
		return false;
	}
	scene_ = obs_canvas_scene_create(canvas_, "Peeko vertical");
	obs_canvas_set_channel(canvas_, 0, obs_scene_get_source(scene_));
	applyLayout();

	if (!startOutput(params, error)) {
		teardown();
		return false;
	}
	obs_log(LOG_INFO, "capture verticale lancée : %ux%u, %s, buffer %d s, dossier %s", kWidth, kHeight,
		encoderId_.toUtf8().constData(), bufferSeconds_, directory_.toUtf8().constData());
	result = stats();
	return true;
}

bool VerticalCapture::startOutput(const QJsonObject &params, QString &error)
{
	obs_data_t *audioSettings = obs_data_create();
	obs_data_set_int(audioSettings, "bitrate", 160);
	audioEncoder_ = obs_audio_encoder_create("ffmpeg_aac", "Peeko vertical (audio)", audioSettings, 0, nullptr);
	obs_data_release(audioSettings);
	if (!audioEncoder_) {
		error = QStringLiteral("Encodeur audio AAC introuvable");
		return false;
	}
	obs_encoder_set_audio(audioEncoder_, obs_get_audio());

	os_mkdirs(directory_.toUtf8().constData());
	obs_data_t *outputSettings = obs_data_create();
	obs_data_set_string(outputSettings, "directory", directory_.toUtf8().constData());
	obs_data_set_string(outputSettings, "format", "Peeko %CCYY-%MM-%DD %hh-%mm-%ss");
	obs_data_set_string(outputSettings, "extension", "mp4");
	obs_data_set_bool(outputSettings, "allow_spaces", true);
	obs_data_set_int(outputSettings, "max_time_sec", bufferSeconds_);
	obs_data_set_int(outputSettings, "max_size_mb", kMaxBufferSizeMb);
	output_ = obs_output_create("replay_buffer", "Peeko vertical (replay)", outputSettings, nullptr);
	obs_data_release(outputSettings);
	if (!output_) {
		error = QStringLiteral("Impossible de créer le Replay Buffer vertical");
		return false;
	}
	obs_output_set_audio_encoder(output_, audioEncoder_, 0);

	const int bitrate = std::clamp(params.value("bitrateKbps").toInt(kDefaultBitrateKbps), 1000, 20000);
	const QString requested = params.value("encoder").toString(QStringLiteral("auto"));
	std::vector<QString> candidates;
	if (requested != QLatin1String("auto"))
		candidates.push_back(requested);
	for (const auto &choice : kEncoders)
		if (requested != QLatin1String(choice.id))
			candidates.push_back(QString::fromLatin1(choice.id));

	QStringList failures;
	for (const QString &id : candidates) {
		const QByteArray idUtf8 = id.toUtf8();
		if (!obs_get_encoder_codec(idUtf8.constData()))
			continue; // encodeur absent sur ce PC
		obs_data_t *videoSettings = obs_data_create();
		obs_data_set_string(videoSettings, "rate_control", "CBR");
		obs_data_set_int(videoSettings, "bitrate", bitrate);
		obs_data_set_int(videoSettings, "keyint_sec", 2);
		if (id == QLatin1String("obs_x264"))
			obs_data_set_string(videoSettings, "preset", "veryfast");
		obs_encoder_t *encoder =
			obs_video_encoder_create(idUtf8.constData(), "Peeko vertical (vidéo)", videoSettings, nullptr);
		obs_data_release(videoSettings);
		if (!encoder)
			continue;
		obs_encoder_set_video(encoder, obs_canvas_get_video(canvas_));
		obs_output_set_video_encoder(output_, encoder);
		obs_encoder_release(videoEncoder_); // l'essai précédent, qui a échoué
		videoEncoder_ = encoder;

		if (obs_output_start(output_)) {
			encoderId_ = id;
			// Connecté seulement maintenant : un échec de démarrage ne doit pas passer pour un arrêt.
			signal_handler_t *handler = obs_output_get_signal_handler(output_);
			signal_handler_connect(handler, "saved", onSavedSignal, this);
			signal_handler_connect(handler, "stop", onStopSignal, this);
			return true;
		}
		const char *lastError = obs_output_get_last_error(output_);
		failures << QStringLiteral("%1 : %2").arg(id, lastError ? QString::fromUtf8(lastError)
									: QStringLiteral("échec"));
		obs_log(LOG_WARNING, "vertical : l'encodeur %s n'a pas démarré (%s)", idUtf8.constData(),
			lastError ? lastError : "?");
	}
	error = failures.isEmpty() ? QStringLiteral("Aucun encodeur vidéo disponible")
				   : QStringLiteral("Aucun encodeur vidéo n'a démarré (%1)").arg(failures.join("; "));
	return false;
}

void VerticalCapture::stop()
{
	if (!canvas_ && !output_)
		return;
	stopping_ = true;
	teardown();
	stopping_ = false;
	obs_log(LOG_INFO, "capture verticale arrêtée");
}

void VerticalCapture::teardown()
{
	if (output_) {
		signal_handler_t *handler = obs_output_get_signal_handler(output_);
		signal_handler_disconnect(handler, "saved", onSavedSignal, this);
		signal_handler_disconnect(handler, "stop", onStopSignal, this);
		if (obs_output_active(output_))
			obs_output_force_stop(output_);
		obs_output_release(output_);
		output_ = nullptr;
	}
	obs_encoder_release(videoEncoder_);
	obs_encoder_release(audioEncoder_);
	videoEncoder_ = audioEncoder_ = nullptr;
	if (canvas_)
		obs_canvas_set_channel(canvas_, 0, nullptr);
	if (scene_) {
		clearItems();
		obs_canvas_scene_remove(scene_);
		obs_scene_release(scene_);
		scene_ = nullptr;
	}
	if (canvas_) {
		obs_canvas_remove(canvas_);
		obs_canvas_release(canvas_);
		canvas_ = nullptr;
	}
	encoderId_.clear();
}

bool VerticalCapture::save(QString &error)
{
	if (!output_) {
		error = QStringLiteral("La capture verticale n'est pas lancée");
		return false;
	}
	calldata_t cd = {};
	proc_handler_call(obs_output_get_proc_handler(output_), "save", &cd);
	calldata_free(&cd);
	return true;
}

QJsonObject VerticalCapture::stats() const
{
	QJsonObject result{{"active", active()}};
	if (!active())
		return result;
	result["encoder"] = encoderId_;
	result["encoderName"] = encoderLabel(encoderId_);
	result["width"] = int(kWidth);
	result["height"] = int(kHeight);
	result["bufferSeconds"] = bufferSeconds_;
	result["directory"] = directory_;
	if (video_t *video = obs_canvas_get_video(canvas_)) {
		result["skippedFrames"] = qint64(video_output_get_skipped_frames(video));
		result["totalFrames"] = qint64(video_output_get_total_frames(video));
	}
	return result;
}

// --- signaux du Replay Buffer (autres fils d'exécution) ---

void VerticalCapture::onSavedSignal(void *data, calldata_t *)
{
	auto *self = static_cast<VerticalCapture *>(data);
	QString path;
	if (self->output_) {
		calldata_t cd = {};
		proc_handler_call(obs_output_get_proc_handler(self->output_), "get_last_replay", &cd);
		const char *raw = calldata_string(&cd, "path");
		path = QString::fromUtf8(raw ? raw : "");
		calldata_free(&cd);
	}
	QMetaObject::invokeMethod(
		self, [self, path]() { emit self->event(QStringLiteral("verticalSaved"), QJsonObject{{"path", path}}); },
		Qt::QueuedConnection);
}

void VerticalCapture::onStopSignal(void *data, calldata_t *cd)
{
	auto *self = static_cast<VerticalCapture *>(data);
	const int code = int(calldata_int(cd, "code"));
	const char *raw = self->output_ ? obs_output_get_last_error(self->output_) : nullptr;
	const QString message = QString::fromUtf8(raw ? raw : "");
	QMetaObject::invokeMethod(
		self,
		[self, code, message]() {
			if (self->stopping_ || !self->output_)
				return;
			obs_log(LOG_WARNING, "capture verticale arrêtée par OBS (code %d) %s", code,
				message.toUtf8().constData());
			self->teardown();
			emit self->event(QStringLiteral("verticalStopped"),
					 QJsonObject{{"code", code}, {"error", message}});
		},
		Qt::QueuedConnection);
}
