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

#include <QMainWindow>

#include <string>

#include "peeko-dock.hpp"

OBS_DECLARE_MODULE()
OBS_MODULE_USE_DEFAULT_LOCALE(PLUGIN_NAME, "en-US")

namespace {

constexpr const char *kDockId = "peeko-dock";

// Le dock appartient à la fenêtre principale d'OBS (Qt le détruit avec elle).
PeekoDock *g_dock = nullptr;

void refresh_dock_state()
{
	if (!g_dock)
		return;
	g_dock->setLiveState(obs_frontend_streaming_active());
	g_dock->setReplayBufferState(obs_frontend_replay_buffer_active());
}

// URL de l'interface web de l'onglet. Sprint 0 : page statique livrée avec le plugin.
// Sprint 1 : interface servie par peeko-engine (http://127.0.0.1:<port>).
std::string ui_url()
{
	char *path = obs_module_file("ui/index.html");
	if (!path)
		return {};
	std::string url = "file:///";
	for (const char *c = path; *c; ++c)
		url += (*c == '\\') ? '/' : *c;
	bfree(path);
	return url;
}

void on_frontend_event(enum obs_frontend_event event, void *)
{
	switch (event) {
	case OBS_FRONTEND_EVENT_FINISHED_LOADING:
		// obs-browser n'est garanti prêt qu'une fois OBS entièrement chargé.
		if (g_dock) {
			const std::string url = ui_url();
			if (!url.empty())
				g_dock->attachBrowser(url);
		}
		refresh_dock_state();
		break;
	case OBS_FRONTEND_EVENT_STREAMING_STARTED:
	case OBS_FRONTEND_EVENT_STREAMING_STOPPED:
	case OBS_FRONTEND_EVENT_REPLAY_BUFFER_STARTED:
	case OBS_FRONTEND_EVENT_REPLAY_BUFFER_STOPPED:
		refresh_dock_state();
		break;
	case OBS_FRONTEND_EVENT_EXIT:
		g_dock = nullptr;
		break;
	default:
		break;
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

	obs_frontend_add_event_callback(on_frontend_event, nullptr);
	obs_log(LOG_INFO, "plugin loaded successfully (version %s)", PLUGIN_VERSION);
	return true;
}

void obs_module_unload(void)
{
	obs_frontend_remove_event_callback(on_frontend_event, nullptr);
	g_dock = nullptr;
	obs_log(LOG_INFO, "plugin unloaded");
}
