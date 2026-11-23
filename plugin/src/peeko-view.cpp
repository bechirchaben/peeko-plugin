#include "peeko-view.hpp"

#include <obs-module.h>
#include <graphics/vec2.h>
#include <graphics/vec4.h>

#include <algorithm>

namespace {

constexpr uint32_t kBlurDownscale = 8;

struct View {
	obs_source_t *self = nullptr;
	obs_weak_source_t *target = nullptr;
	bool blur = false;
	gs_effect_t *effect = nullptr;
	gs_texrender_t *small = nullptr;
};

obs_source_t *targetOf(const View *view)
{
	return view->target ? obs_weak_source_get_source(view->target) : nullptr;
}

const char *viewName(void *)
{
	return "Peeko";
}

void viewUpdate(void *data, obs_data_t *settings)
{
	auto *view = static_cast<View *>(data);
	obs_weak_source_release(view->target);
	view->target = nullptr;
	obs_source_t *source = obs_get_source_by_name(obs_data_get_string(settings, "source"));
	if (source) {
		view->target = obs_source_get_weak_source(source);
		obs_source_release(source);
	}
	view->blur = obs_data_get_bool(settings, "blur");
}

void *viewCreate(obs_data_t *settings, obs_source_t *source)
{
	auto *view = new View();
	view->self = source;
	char *path = obs_module_file("effects/peeko-blur.effect");
	obs_enter_graphics();
	if (path)
		view->effect = gs_effect_create_from_file(path, nullptr);
	view->small = gs_texrender_create(GS_RGBA, GS_ZS_NONE);
	obs_leave_graphics();
	if (!view->effect)
		blog(LOG_WARNING, "[peeko] effet de flou introuvable (%s) : fond sans flou", path ? path : "?");
	bfree(path);
	viewUpdate(view, settings);
	return view;
}

void viewDestroy(void *data)
{
	auto *view = static_cast<View *>(data);
	obs_weak_source_release(view->target);
	obs_enter_graphics();
	gs_effect_destroy(view->effect);
	gs_texrender_destroy(view->small);
	obs_leave_graphics();
	delete view;
}

uint32_t viewWidth(void *data)
{
	obs_source_t *target = targetOf(static_cast<View *>(data));
	const uint32_t width = target ? obs_source_get_width(target) : 0;
	obs_source_release(target);
	return width;
}

uint32_t viewHeight(void *data)
{
	obs_source_t *target = targetOf(static_cast<View *>(data));
	const uint32_t height = target ? obs_source_get_height(target) : 0;
	obs_source_release(target);
	return height;
}

void renderBlurred(View *view, obs_source_t *target, uint32_t width, uint32_t height)
{
	const uint32_t smallWidth = std::max(1u, width / kBlurDownscale);
	const uint32_t smallHeight = std::max(1u, height / kBlurDownscale);

	// 1. la source, réduite dans une petite texture
	gs_texrender_reset(view->small);
	if (gs_texrender_begin(view->small, smallWidth, smallHeight)) {
		struct vec4 clear;
		vec4_zero(&clear);
		gs_clear(GS_CLEAR_COLOR, &clear, 0.0f, 0);
		gs_ortho(0.0f, float(width), 0.0f, float(height), -100.0f, 100.0f);
		obs_source_video_render(target);
		gs_texrender_end(view->small);
	}
	gs_texture_t *texture = gs_texrender_get_texture(view->small);
	if (!texture)
		return;

	// 2. agrandie à la taille réelle avec le flou
	struct vec2 texel;
	vec2_set(&texel, 1.0f / float(smallWidth), 1.0f / float(smallHeight));
	gs_effect_set_texture(gs_effect_get_param_by_name(view->effect, "image"), texture);
	gs_effect_set_vec2(gs_effect_get_param_by_name(view->effect, "texel"), &texel);

	gs_blend_state_push();
	gs_blend_function(GS_BLEND_ONE, GS_BLEND_ZERO);
	while (gs_effect_loop(view->effect, "Draw"))
		gs_draw_sprite(texture, 0, width, height);
	gs_blend_state_pop();
}

void viewRender(void *data, gs_effect_t *)
{
	auto *view = static_cast<View *>(data);
	obs_source_t *target = targetOf(view);
	if (!target)
		return;
	const uint32_t width = obs_source_get_width(target);
	const uint32_t height = obs_source_get_height(target);
	if (width && height) {
		if (view->blur && view->effect && view->small)
			renderBlurred(view, target, width, height);
		else
			obs_source_video_render(target);
	}
	obs_source_release(target);
}

} // namespace

namespace peeko {

void registerViewSource()
{
	obs_source_info info = {};
	info.id = kViewSourceId;
	info.type = OBS_SOURCE_TYPE_INPUT;
	// CAP_DISABLED : n'apparaît pas dans la liste « Ajouter une source » d'OBS.
	info.output_flags = OBS_SOURCE_VIDEO | OBS_SOURCE_CUSTOM_DRAW | OBS_SOURCE_CAP_DISABLED;
	info.get_name = viewName;
	info.create = viewCreate;
	info.destroy = viewDestroy;
	info.update = viewUpdate;
	info.get_width = viewWidth;
	info.get_height = viewHeight;
	info.video_render = viewRender;
	obs_register_source(&info);
}

} // namespace peeko
