/* A bare wlroots compositor: it brings up the backend and paints every
 * output a solid colour. No windows and no input handling yet. */
#include <signal.h>
#include <stdlib.h>
#include <wayland-server-core.h>
#include <wlr/backend.h>
#include <wlr/render/allocator.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_output.h>
#include <wlr/util/log.h>

struct server {
	struct wl_display *display;
	struct wlr_backend *backend;
	struct wlr_renderer *renderer;
	struct wlr_allocator *allocator;
	struct wl_listener new_output;
};

struct output {
	struct server *server;
	struct wlr_output *wlr_output;
	struct wl_listener frame;
	struct wl_listener destroy;
};

static void output_frame(struct wl_listener *listener, void *data) {
	(void)data;
	struct output *output = wl_container_of(listener, output, frame);
	struct wlr_output *wlr_output = output->wlr_output;
	struct wlr_renderer *renderer = output->server->renderer;

	if (!wlr_output_attach_render(wlr_output, NULL)) {
		return;
	}
	const float color[4] = {0.08f, 0.10f, 0.16f, 1.0f};
	wlr_renderer_begin(renderer, wlr_output->width, wlr_output->height);
	wlr_renderer_clear(renderer, color);
	wlr_renderer_end(renderer);
	wlr_output_commit(wlr_output);
}

static void output_destroy(struct wl_listener *listener, void *data) {
	(void)data;
	struct output *output = wl_container_of(listener, output, destroy);
	wl_list_remove(&output->frame.link);
	wl_list_remove(&output->destroy.link);
	free(output);
}

static void server_new_output(struct wl_listener *listener, void *data) {
	struct server *server = wl_container_of(listener, server, new_output);
	struct wlr_output *wlr_output = data;

	if (!wlr_output_init_render(wlr_output, server->allocator,
			server->renderer)) {
		wlr_log(WLR_ERROR, "cannot render to output %s", wlr_output->name);
		return;
	}
	if (!wl_list_empty(&wlr_output->modes)) {
		wlr_output_set_mode(wlr_output,
			wlr_output_preferred_mode(wlr_output));
	}

	struct output *output = calloc(1, sizeof(*output));
	if (output == NULL) {
		return;
	}
	output->server = server;
	output->wlr_output = wlr_output;
	output->frame.notify = output_frame;
	wl_signal_add(&wlr_output->events.frame, &output->frame);
	output->destroy.notify = output_destroy;
	wl_signal_add(&wlr_output->events.destroy, &output->destroy);

	wlr_output_enable(wlr_output, true);
	if (!wlr_output_commit(wlr_output)) {
		wlr_log(WLR_ERROR, "cannot enable output %s", wlr_output->name);
		return;
	}
	wlr_log(WLR_INFO, "output ready: %s", wlr_output->name);
}

static int handle_signal(int signal_number, void *data) {
	wlr_log(WLR_INFO, "signal %d, stopping", signal_number);
	wl_display_terminate(data);
	return 0;
}

int main(void) {
	wlr_log_init(WLR_INFO, NULL);
	struct server server = {0};
	int status = EXIT_FAILURE;

	server.display = wl_display_create();
	if (server.display == NULL) {
		return status;
	}
	struct wl_event_loop *loop = wl_display_get_event_loop(server.display);
	struct wl_event_source *on_int =
		wl_event_loop_add_signal(loop, SIGINT, handle_signal, server.display);
	struct wl_event_source *on_term =
		wl_event_loop_add_signal(loop, SIGTERM, handle_signal, server.display);

	server.backend = wlr_backend_autocreate(server.display);
	if (server.backend == NULL) {
		goto out;
	}
	server.renderer = wlr_renderer_autocreate(server.backend);
	if (server.renderer == NULL ||
			!wlr_renderer_init_wl_display(server.renderer, server.display)) {
		goto out;
	}
	server.allocator =
		wlr_allocator_autocreate(server.backend, server.renderer);
	if (server.allocator == NULL ||
			!wlr_compositor_create(server.display, server.renderer)) {
		goto out;
	}

	server.new_output.notify = server_new_output;
	wl_signal_add(&server.backend->events.new_output, &server.new_output);

	const char *socket = wl_display_add_socket_auto(server.display);
	if (socket == NULL || !wlr_backend_start(server.backend)) {
		goto out;
	}
	wlr_log(WLR_INFO, "running on WAYLAND_DISPLAY=%s", socket);
	wl_display_run(server.display);
	status = EXIT_SUCCESS;

out:
	wl_display_destroy_clients(server.display);
	wl_event_source_remove(on_int);
	wl_event_source_remove(on_term);
	/* Destroying the display also destroys the backend. */
	wl_display_destroy(server.display);
	return status;
}
