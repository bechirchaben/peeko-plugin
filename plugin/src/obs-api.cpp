#include "obs-api.hpp"

#include <obs-frontend-api.h>
#include <obs.h>
#include <graphics/graphics.h>
#include <graphics/matrix4.h>
#include <graphics/vec3.h>
#include <graphics/vec4.h>
#include <util/platform.h>

#include <QBuffer>
#include <QByteArray>
#include <QImage>
#include <QJsonArray>

#include <algorithm>
#include <cstring>

namespace peeko::obs {

namespace {

constexpr int kJpegQuality = 85;

QString currentSceneName()
{
	obs_source_t *scene = obs_frontend_get_current_scene();
	if (!scene)
		return {};
	QString name = QString::fromUtf8(obs_source_get_name(scene));
	obs_source_release(scene);
	return name;
}

// Rend `source` dans une image RGBA de w×h (même principe que les captures d'obs-websocket).
QImage renderSource(obs_source_t *source, uint32_t sourceWidth, uint32_t sourceHeight, uint32_t w, uint32_t h)
{
	QImage image(int(w), int(h), QImage::Format_RGBA8888);
	image.fill(Qt::black);

	obs_enter_graphics();
	gs_texrender_t *texrender = gs_texrender_create(GS_RGBA, GS_ZS_NONE);
	gs_stagesurf_t *stagesurface = gs_stagesurface_create(w, h, GS_RGBA);

	gs_texrender_reset(texrender);
	if (gs_texrender_begin(texrender, w, h)) {
		struct vec4 background;
		vec4_zero(&background);
		gs_clear(GS_CLEAR_COLOR, &background, 0.0f, 0);
		gs_ortho(0.0f, float(sourceWidth), 0.0f, float(sourceHeight), -100.0f, 100.0f);

		gs_blend_state_push();
		gs_blend_function(GS_BLEND_ONE, GS_BLEND_ZERO);
		obs_source_inc_showing(source);
		obs_source_video_render(source);
		obs_source_dec_showing(source);
		gs_blend_state_pop();
		gs_texrender_end(texrender);

		gs_stage_texture(stagesurface, gs_texrender_get_texture(texrender));
		uint8_t *data = nullptr;
		uint32_t linesize = 0;
		if (gs_stagesurface_map(stagesurface, &data, &linesize)) {
			const size_t rowBytes = size_t(w) * 4;
			for (uint32_t y = 0; y < h; ++y)
				std::memcpy(image.scanLine(int(y)), data + size_t(y) * linesize, rowBytes);
			gs_stagesurface_unmap(stagesurface);
		}
	}

	gs_stagesurface_destroy(stagesurface);
	gs_texrender_destroy(texrender);
	obs_leave_graphics();
	return image;
}

// Boîte englobante de la source sur le canevas (position, échelle, rotation, recadrage et
// « bounding box » compris), en proportions du canevas. Null si la source est hors champ.
QJsonValue itemRect(obs_sceneitem_t *item, double canvasWidth, double canvasHeight)
{
	struct matrix4 transform;
	obs_sceneitem_get_box_transform(item, &transform);

	constexpr float corners[4][2] = {{0.0f, 0.0f}, {1.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}};
	double minX = 1e12, minY = 1e12, maxX = -1e12, maxY = -1e12;
	for (const auto &corner : corners) {
		struct vec3 point;
		vec3_set(&point, corner[0], corner[1], 0.0f);
		vec3_transform(&point, &point, &transform);
		minX = std::min(minX, double(point.x));
		maxX = std::max(maxX, double(point.x));
		minY = std::min(minY, double(point.y));
		maxY = std::max(maxY, double(point.y));
	}

	minX = std::clamp(minX, 0.0, canvasWidth);
	maxX = std::clamp(maxX, 0.0, canvasWidth);
	minY = std::clamp(minY, 0.0, canvasHeight);
	maxY = std::clamp(maxY, 0.0, canvasHeight);
	if (maxX - minX < 1.0 || maxY - minY < 1.0)
		return QJsonValue::Null;

	return QJsonObject{
		{"x", minX / canvasWidth},
		{"y", minY / canvasHeight},
		{"w", (maxX - minX) / canvasWidth},
		{"h", (maxY - minY) / canvasHeight},
	};
}

} // namespace

bool sceneItems(const QString &name, QJsonObject &out, QString &error)
{
	const QByteArray utf8 = name.toUtf8();
	obs_source_t *sceneSource = obs_get_source_by_name(utf8.constData());
	obs_scene_t *scene = sceneSource ? obs_scene_from_source(sceneSource) : nullptr;
	if (!scene) {
		if (sceneSource)
			obs_source_release(sceneSource);
		error = QStringLiteral("Scène introuvable : %1").arg(name);
		return false;
	}

	struct obs_video_info ovi = {};
	obs_get_video_info(&ovi);
	struct Context {
		QJsonArray items;
		double width;
		double height;
	} context{{}, double(ovi.base_width), double(ovi.base_height)};

	obs_scene_enum_items(
		scene,
		[](obs_scene_t *, obs_sceneitem_t *item, void *param) {
			auto *ctx = static_cast<Context *>(param);
			obs_source_t *source = obs_sceneitem_get_source(item);
			const char *type = obs_source_get_id(source);
			const char *typeName = obs_source_get_display_name(type);
			ctx->items.append(QJsonObject{
				{"id", qint64(obs_sceneitem_get_id(item))},
				{"name", QString::fromUtf8(obs_source_get_name(source))},
				{"type", QString::fromUtf8(type ? type : "")},
				{"typeName", QString::fromUtf8(typeName ? typeName : "")},
				{"visible", obs_sceneitem_visible(item)},
				{"rect", itemRect(item, ctx->width, ctx->height)},
			});
			return true;
		},
		&context);
	obs_source_release(sceneSource);

	// OBS énumère du bas vers le haut : on inverse pour suivre l'ordre de la liste « Sources ».
	QJsonArray topFirst;
	for (qsizetype i = context.items.size() - 1; i >= 0; --i)
		topFirst.append(context.items.at(i));

	out = QJsonObject{
		{"canvasWidth", int(ovi.base_width)},
		{"canvasHeight", int(ovi.base_height)},
		{"items", topFirst},
	};
	return true;
}

QJsonObject status()
{
	QJsonObject result{
		{"streaming", obs_frontend_streaming_active()},
		{"replayBuffer", obs_frontend_replay_buffer_active()},
		{"recording", obs_frontend_recording_active()},
		{"currentScene", currentSceneName()},
	};
	struct obs_video_info ovi = {};
	if (obs_get_video_info(&ovi)) {
		result["canvasWidth"] = int(ovi.base_width);
		result["canvasHeight"] = int(ovi.base_height);
	}
	result["perf"] = perf();
	return result;
}

QJsonObject perf()
{
	// Mesure du processeur depuis l'appel précédent (le moteur interroge toutes les quelques secondes).
	static os_cpu_usage_info_t *cpu = os_cpu_usage_info_start();
	QJsonObject result{
		{"cpu", cpu ? os_cpu_usage_info_query(cpu) : 0.0},
		{"fps", obs_get_active_fps()},
		{"frameTimeMs", double(obs_get_average_frame_time_ns()) / 1e6},
		{"renderLagged", qint64(obs_get_lagged_frames())},
		{"renderTotal", qint64(obs_get_total_frames())},
	};
	if (video_t *video = obs_get_video()) {
		result["encodeSkipped"] = qint64(video_output_get_skipped_frames(video));
		result["encodeTotal"] = qint64(video_output_get_total_frames(video));
	}
	return result;
}

QJsonObject sceneList()
{
	struct obs_frontend_source_list scenes = {};
	obs_frontend_get_scenes(&scenes);
	QJsonArray list;
	for (size_t i = 0; i < scenes.sources.num; ++i)
		list.append(QJsonObject{{"name", QString::fromUtf8(obs_source_get_name(scenes.sources.array[i]))}});
	obs_frontend_source_list_free(&scenes);
	return QJsonObject{{"scenes", list}, {"current", currentSceneName()}};
}

QJsonObject audioSources()
{
	QJsonArray list;
	obs_enum_sources(
		[](void *param, obs_source_t *source) {
			if (obs_source_get_output_flags(source) & OBS_SOURCE_AUDIO) {
				const char *id = obs_source_get_id(source);
				static_cast<QJsonArray *>(param)->append(QJsonObject{
					{"name", QString::fromUtf8(obs_source_get_name(source))},
					{"type", QString::fromUtf8(id)},
					{"typeName", QString::fromUtf8(obs_source_get_display_name(id))},
					{"muted", obs_source_muted(source)},
				});
			}
			return true;
		},
		&list);
	return QJsonObject{{"sources", list}};
}

bool screenshotSource(const QString &name, int width, QJsonObject &out, QString &error)
{
	const QByteArray utf8 = name.toUtf8();
	obs_source_t *source = obs_get_source_by_name(utf8.constData());
	if (!source) {
		error = QStringLiteral("Source introuvable : %1").arg(name);
		return false;
	}

	const uint32_t sourceWidth = obs_source_get_width(source);
	const uint32_t sourceHeight = obs_source_get_height(source);
	if (sourceWidth == 0 || sourceHeight == 0) {
		obs_source_release(source);
		error = QStringLiteral("« %1 » n'affiche rien pour l'instant").arg(name);
		return false;
	}

	const uint32_t w = std::clamp<uint32_t>(uint32_t(std::max(width, 16)), 16, sourceWidth);
	const uint32_t h = std::max<uint32_t>(1, uint32_t(double(w) * sourceHeight / sourceWidth + 0.5));
	const QImage image = renderSource(source, sourceWidth, sourceHeight, w, h);
	obs_source_release(source);

	QByteArray bytes;
	QBuffer buffer(&bytes);
	buffer.open(QIODevice::WriteOnly);
	if (!image.convertToFormat(QImage::Format_RGB888).save(&buffer, "JPG", kJpegQuality)) {
		error = QStringLiteral("Encodage de la capture impossible");
		return false;
	}

	out = QJsonObject{
		{"image", QStringLiteral("data:image/jpeg;base64,") + QString::fromLatin1(bytes.toBase64())},
		{"width", int(w)},
		{"height", int(h)},
		{"sourceWidth", int(sourceWidth)},
		{"sourceHeight", int(sourceHeight)},
	};
	return true;
}

} // namespace peeko::obs
