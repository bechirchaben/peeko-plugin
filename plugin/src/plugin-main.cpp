/*
Peeko - clips automatiques pour les réseaux sociaux
Copyright (C) 2026 Peeko

This program is free software; you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation; either version 2 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License along
with this program. If not, see <https://www.gnu.org/licenses/>
*/

#include <obs-module.h>
#include <obs-frontend-api.h>
#include <plugin-support.h>

#include <QCoreApplication>
#include <QDateTime>
#include <QMainWindow>
#include <QMetaObject>

#include "audio-meter.hpp"
#include "engine-bridge.hpp"
#include "obs-api.hpp"
#include "peeko-dock.hpp"
#include "peeko-view.hpp"
#include "vertical-capture.hpp"

OBS_DECLARE_MODULE()
OBS_MODULE_USE_DEFAULT_LOCALE(PLUGIN_NAME, "en-US")

namespace {

constexpr const char *kDockId = "peeko-dock";
constexpr const char *kHotkeySaveKey = "peeko-clip-hotkey";

// Le dock appartient à la fenêtre principale d'OBS (Qt le détruit avec elle).
PeekoDock *g_dock = nullptr;
EngineBridge *g_engine = nullptr;
VerticalCapture *g_vertical = nullptr;
AudioMeter *g_meter = nullptr;
obs_hotkey_id g_clipHotkey = OBS_INVALID_HOTKEY_ID;

void start_engine()
{
	g_engine = new EngineBridge();
	g_engine->setVerticalCapture(g_vertical);
	g_engine->setAudioMeter(g_meter);
	QObject::connect(g_meter, &AudioMeter::level, g_engine,
			 [](double time, double rms, double peak, const QByteArray &pcm) {
				 if (!g_engine)
					 return;
				 QJsonObject data{{"t", time}, {"rms", rms}, {"peak", peak}};
				 if (!pcm.isEmpty())
					 data["pcm"] = QString::fromLatin1(pcm.toBase64());
				 g_engine->sendEvent(QStringLiteral("audioLevel"), data);
			 });
	QObject::connect(g_vertical, &VerticalCapture::event, g_engine,
			 [](const QString &name, const QJsonObject &data) {
				 if (g_engine)
					 g_engine->sendEvent(name, data);
			 });
	QObject::connect(g_engine, &EngineBridge::ready, g_dock, [](const QString &url) {
		if (g_dock)
			g_dock->showEngineUi(url);
	});
	QObject::connect(g_engine, &EngineBridge::failed, g_dock, [](const QString &message) {
		if (g_dock)
			g_dock->showMessage(message);
	});
	g_engine->start();
}

void stop_vertical()
{
	delete g_meter; // retire la mesure du micro avant la fermeture d'OBS
	g_meter = nullptr;
	delete g_vertical; // arrête le canevas, l'encodeur et le Replay Buffer verticaux
	g_vertical = nullptr;
}

void stop_engine()
{
	delete g_engine; // arrête le moteur proprement
	g_engine = nullptr;
}

void forward(const char *event, const QJsonObject &data = {})
{
	if (g_engine)
		g_engine->sendEvent(QString::fromLatin1(event), data);
}

void on_frontend_event(enum obs_frontend_event event, void *)
{
	switch (event) {
	case OBS_FRONTEND_EVENT_FINISHED_LOADING:
		// obs-browser et les scènes ne sont prêts qu'une fois OBS entièrement chargé.
		start_engine();
		break;
	case OBS_FRONTEND_EVENT_STREAMING_STARTED:
		forward("streamingStarted");
		break;
	case OBS_FRONTEND_EVENT_STREAMING_STOPPED:
		forward("streamingStopped");
		break;
	case OBS_FRONTEND_EVENT_REPLAY_BUFFER_STARTED:
		forward("replayBufferStarted");
		break;
	case OBS_FRONTEND_EVENT_REPLAY_BUFFER_STOPPED:
		forward("replayBufferStopped");
		break;
	case OBS_FRONTEND_EVENT_RECORDING_STARTED:
		forward("recordingStarted");
		break;
	case OBS_FRONTEND_EVENT_RECORDING_STOPPED:
		forward("recordingStopped");
		break;
	case OBS_FRONTEND_EVENT_SCENE_CHANGED:
		if (g_vertical)
			g_vertical->onSceneChanged();
		forward("sceneChanged", QJsonObject{{"name", peeko::obs::status().value("currentScene")}});
		break;
	case OBS_FRONTEND_EVENT_SCENE_COLLECTION_CHANGING:
		if (g_vertical)
			g_vertical->onCollectionChanging();
		break;
	case OBS_FRONTEND_EVENT_SCENE_COLLECTION_CHANGED:
		if (g_vertical)
			g_vertical->onSceneChanged();
		forward("sceneListChanged");
		break;
	case OBS_FRONTEND_EVENT_SCENE_LIST_CHANGED:
		forward("sceneListChanged");
		break;
	case OBS_FRONTEND_EVENT_EXIT:
		stop_vertical(); // avant la fermeture d'OBS : le canevas doit être libéré tant que libobs tourne
		stop_engine();
		g_dock = nullptr;
		break;
	default:
		break;
	}
}

// Raccourci « Peeko : Clip ! » (Paramètres > Raccourcis d'OBS). Appelé sur le fil des raccourcis.
void on_clip_hotkey(void *, obs_hotkey_id, obs_hotkey_t *, bool pressed)
{
	if (!pressed)
		return;
	const qint64 time = QDateTime::currentMSecsSinceEpoch();
	QMetaObject::invokeMethod(
		qApp, [time]() { forward("clipHotkey", QJsonObject{{"time", double(time) / 1000.0}}); },
		Qt::QueuedConnection);
}

// Les touches choisies sont gardées dans la collection de scènes, comme les raccourcis d'OBS.
void on_frontend_save(obs_data_t *data, bool saving, void *)
{
	if (saving) {
		obs_data_array_t *keys = obs_hotkey_save(g_clipHotkey);
		obs_data_set_array(data, kHotkeySaveKey, keys);
		obs_data_array_release(keys);
	} else {
		obs_data_array_t *keys = obs_data_get_array(data, kHotkeySaveKey);
		obs_hotkey_load(g_clipHotkey, keys);
		obs_data_array_release(keys);
	}
}

} // namespace

bool obs_module_load(void)
{
	auto *mainWindow = static_cast<QMainWindow *>(obs_frontend_get_main_window());
	g_dock = new PeekoDock(mainWindow);

	if (!obs_frontend_add_dock_by_id(kDockId, obs_module_text("Peeko.DockTitle"), g_dock)) {
		obs_log(LOG_ERROR, "impossible d'ajouter l'onglet Peeko");
		delete g_dock;
		g_dock = nullptr;
		return false;
	}

	peeko::registerViewSource();
	g_vertical = new VerticalCapture();
	g_meter = new AudioMeter();
	g_clipHotkey = obs_hotkey_register_frontend("peeko.clip", obs_module_text("Peeko.Hotkey.Clip"), on_clip_hotkey,
						    nullptr);
	obs_frontend_add_save_callback(on_frontend_save, nullptr);
	obs_frontend_add_event_callback(on_frontend_event, nullptr);
	obs_log(LOG_INFO, "plugin loaded successfully (version %s)", PLUGIN_VERSION);
	return true;
}

void obs_module_unload(void)
{
	obs_frontend_remove_event_callback(on_frontend_event, nullptr);
	obs_frontend_remove_save_callback(on_frontend_save, nullptr);
	obs_hotkey_unregister(g_clipHotkey);
	stop_vertical();
	stop_engine();
	g_dock = nullptr;
	obs_log(LOG_INFO, "plugin unloaded");
}
