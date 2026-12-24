/* penguini-prompt: a small floating box that takes a request from the user.
 * It writes "request <text>" or "stop" lines to stdout. From stdin it reads:
 *   busy          a request is running
 *   idle          it has finished
 *   clear         forget the previous plan and activity
 *   plan <text>   show this plan, replacing the last one
 *   add <text>    append to the activity log as it streams in
 *   voice         voice input is available: show the Speak button
 *   heard <text>  what was said since "mic start" (may be empty)
 * where <text> has newlines and backslashes C-escaped.
 * The Speak button writes "mic start" and "mic stop" lines.
 *
 * It uses the X11 backend (XWayland on a Wayland desktop) because a native
 * Wayland window on GNOME cannot keep itself on top or move itself. */
#include <gtk/gtk.h>
#include <stdio.h>
#include <string.h>

#define DRAG_OPACITY 0.4
#define MIN_WIDTH 280
#define MIN_HEIGHT 100

struct drag {
	GtkWindow *window;
	gboolean active;
	gboolean resizing;
	/* Pointer position and window geometry when the drag began. */
	double start_x, start_y;
	int x, y, width, height;
};

static struct drag move_drag, resize_drag;

/* While busy, typing is disabled so the agent cannot send itself requests,
 * and the button stops it instead. */
static gboolean busy;
static GtkWidget *text_view, *send_button;
static GtkWidget *input_scroll, *plan_label, *log_scroll, *log_view;
static gboolean expanded;
static GtkWidget *mic_button;
static gboolean recording;

static void mic_clicked(GtkButton *button, gpointer data) {
	(void)data;
	recording = !recording;
	puts(recording ? "mic start" : "mic stop");
	fflush(stdout);
	gtk_button_set_label(button, recording ? "● Done" : "Transcribing…");
	gtk_widget_set_sensitive(GTK_WIDGET(button), recording);
}

/* Put the words in the input, for the user to check before sending. */
static void heard(const char *words) {
	recording = FALSE;
	gtk_button_set_label(GTK_BUTTON(mic_button), "Speak");
	gtk_widget_set_sensitive(mic_button, !busy);
	if (*words == '\0') {
		return;
	}
	GtkTextBuffer *buffer =
		gtk_text_view_get_buffer(GTK_TEXT_VIEW(text_view));
	if (gtk_text_buffer_get_char_count(buffer) > 0) {
		gtk_text_buffer_insert_at_cursor(buffer, " ", -1);
	}
	gtk_text_buffer_insert_at_cursor(buffer, words, -1);
	gtk_widget_grab_focus(text_view);
}

/* Make room for the plan and activity the first time there is some. */
static void expand(void) {
	if (expanded) {
		return;
	}
	expanded = TRUE;
	GtkWidget *column = gtk_widget_get_parent(input_scroll);
	gtk_box_set_child_packing(GTK_BOX(column), input_scroll, FALSE, FALSE, 0,
		GTK_PACK_START);
	gtk_widget_set_size_request(input_scroll, -1, 48);
	gtk_widget_show(log_view);
	gtk_widget_show(log_scroll);
	GtkWindow *window = GTK_WINDOW(gtk_widget_get_toplevel(column));
	int width, height;
	gtk_window_get_size(window, &width, &height);
	gtk_window_resize(window, width, MAX(height, 380));
}

static void append_log(const char *text) {
	expand();
	GtkTextBuffer *buffer =
		gtk_text_view_get_buffer(GTK_TEXT_VIEW(log_view));
	GtkTextIter end;
	gtk_text_buffer_get_end_iter(buffer, &end);
	gtk_text_buffer_insert(buffer, &end, text, -1);
	/* Follow the newest line. */
	gtk_text_buffer_get_end_iter(buffer, &end);
	GtkTextMark *mark = gtk_text_buffer_create_mark(buffer, NULL, &end, FALSE);
	gtk_text_view_scroll_mark_onscreen(GTK_TEXT_VIEW(log_view), mark);
	gtk_text_buffer_delete_mark(buffer, mark);
}

static void set_busy(gboolean value) {
	busy = value;
	gtk_widget_set_sensitive(text_view, !busy);
	gtk_button_set_label(GTK_BUTTON(send_button), busy ? "Stop" : "Send");
	gtk_widget_set_sensitive(mic_button, !busy || recording);
	if (!busy) {
		gtk_widget_grab_focus(text_view);
	}
}

static gboolean drag_begin(GtkWidget *widget, GdkEventButton *event,
		struct drag *drag) {
	(void)widget;
	if (event->type != GDK_BUTTON_PRESS || event->button != GDK_BUTTON_PRIMARY) {
		return FALSE;
	}
	drag->active = TRUE;
	drag->start_x = event->x_root;
	drag->start_y = event->y_root;
	gtk_window_get_position(drag->window, &drag->x, &drag->y);
	gtk_window_get_size(drag->window, &drag->width, &drag->height);
	if (!drag->resizing) {
		gtk_widget_set_opacity(GTK_WIDGET(drag->window), DRAG_OPACITY);
	}
	return TRUE;
}

static gboolean drag_motion(GtkWidget *widget, GdkEventMotion *event,
		struct drag *drag) {
	(void)widget;
	if (!drag->active) {
		return FALSE;
	}
	int dx = (int)(event->x_root - drag->start_x);
	int dy = (int)(event->y_root - drag->start_y);
	if (drag->resizing) {
		gtk_window_resize(drag->window, MAX(MIN_WIDTH, drag->width + dx),
			MAX(MIN_HEIGHT, drag->height + dy));
	} else {
		gtk_window_move(drag->window, drag->x + dx, drag->y + dy);
	}
	return TRUE;
}

static void drag_stop(struct drag *drag) {
	drag->active = FALSE;
	gtk_widget_set_opacity(GTK_WIDGET(drag->window), 1.0);
}

static gboolean drag_end(GtkWidget *widget, GdkEventButton *event,
		struct drag *drag) {
	(void)widget;
	if (!drag->active || event->button != GDK_BUTTON_PRIMARY) {
		return FALSE;
	}
	drag_stop(drag);
	return TRUE;
}

/* The release never arrives if something else takes the pointer. */
static gboolean drag_broken(GtkWidget *widget, GdkEventGrabBroken *event,
		struct drag *drag) {
	(void)widget;
	(void)event;
	drag_stop(drag);
	return FALSE;
}

static GtkWidget *drag_handle(GtkWidget *child, struct drag *drag) {
	GtkWidget *box = gtk_event_box_new();
	gtk_container_add(GTK_CONTAINER(box), child);
	gtk_widget_add_events(box, GDK_BUTTON_PRESS_MASK |
		GDK_BUTTON_RELEASE_MASK | GDK_BUTTON1_MOTION_MASK);
	g_signal_connect(box, "button-press-event", G_CALLBACK(drag_begin), drag);
	g_signal_connect(box, "motion-notify-event", G_CALLBACK(drag_motion), drag);
	g_signal_connect(box, "button-release-event", G_CALLBACK(drag_end), drag);
	g_signal_connect(box, "grab-broken-event", G_CALLBACK(drag_broken), drag);
	return box;
}

static void send_request(GtkTextView *view) {
	GtkTextBuffer *buffer = gtk_text_view_get_buffer(view);
	GtkTextIter start, end;
	gtk_text_buffer_get_bounds(buffer, &start, &end);
	char *text = gtk_text_buffer_get_text(buffer, &start, &end, FALSE);

	g_strdelimit(text, "\r\n", ' ');
	g_strstrip(text);
	if (*text != '\0') {
		printf("request %s\n", text);
		fflush(stdout);
		gtk_text_buffer_set_text(buffer, "", -1);
	}
	g_free(text);
	gtk_widget_grab_focus(GTK_WIDGET(view));
}

static void send_clicked(GtkButton *button, GtkTextView *view) {
	(void)button;
	if (busy) {
		puts("stop");
		fflush(stdout);
	} else {
		send_request(view);
	}
}

static gboolean status_received(GIOChannel *channel, GIOCondition condition,
		gpointer data) {
	(void)condition;
	(void)data;
	char *line = NULL;
	if (g_io_channel_read_line(channel, &line, NULL, NULL, NULL)
			!= G_IO_STATUS_NORMAL) {
		return G_SOURCE_REMOVE;
	}
	line[strcspn(line, "\n")] = '\0';
	if (strcmp(line, "busy") == 0 || strcmp(line, "idle") == 0) {
		set_busy(line[0] == 'b');
	} else if (strcmp(line, "voice") == 0) {
		gtk_widget_show(mic_button);
	} else if (strcmp(line, "heard") == 0) {
		heard("");
	} else if (g_str_has_prefix(line, "heard ")) {
		char *text = g_strcompress(line + 6);
		heard(text);
		g_free(text);
	} else if (strcmp(line, "clear") == 0) {
		gtk_widget_hide(plan_label);
		gtk_text_buffer_set_text(
			gtk_text_view_get_buffer(GTK_TEXT_VIEW(log_view)), "", -1);
	} else if (g_str_has_prefix(line, "plan ")) {
		char *text = g_strcompress(line + 5);
		expand();
		gtk_label_set_text(GTK_LABEL(plan_label), text);
		gtk_widget_show(plan_label);
		g_free(text);
	} else if (g_str_has_prefix(line, "add ")) {
		char *text = g_strcompress(line + 4);
		append_log(text);
		g_free(text);
	}
	g_free(line);
	return G_SOURCE_CONTINUE;
}

/* Enter sends, Shift+Enter starts a new line, Escape closes. */
static gboolean key_pressed(GtkWidget *widget, GdkEventKey *event,
		gpointer data) {
	(void)data;
	GtkTextView *view = GTK_TEXT_VIEW(widget);
	/* Leave keys alone while an input method is composing text. */
	if (gtk_text_view_im_context_filter_keypress(view, event)) {
		return TRUE;
	}
	if (event->keyval == GDK_KEY_Escape) {
		gtk_main_quit();
		return TRUE;
	}
	if ((event->keyval == GDK_KEY_Return || event->keyval == GDK_KEY_KP_Enter)
			&& !(event->state & GDK_SHIFT_MASK)) {
		send_request(view);
		return TRUE;
	}
	return FALSE;
}

int main(int argc, char **argv) {
	gdk_set_allowed_backends("x11");
	gtk_init(&argc, &argv);

	GtkWidget *window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
	gtk_window_set_title(GTK_WINDOW(window), "Penguini");
	gtk_window_set_default_size(GTK_WINDOW(window), 420, 130);
	gtk_window_set_decorated(GTK_WINDOW(window), FALSE);
	gtk_window_set_keep_above(GTK_WINDOW(window), TRUE);
	gtk_window_stick(GTK_WINDOW(window)); /* show on every workspace */
	g_signal_connect(window, "destroy", G_CALLBACK(gtk_main_quit), NULL);

	move_drag.window = resize_drag.window = GTK_WINDOW(window);
	resize_drag.resizing = TRUE;

	GtkWidget *column = gtk_box_new(GTK_ORIENTATION_VERTICAL, 4);
	gtk_container_set_border_width(GTK_CONTAINER(column), 6);
	gtk_container_add(GTK_CONTAINER(window), column);

	/* Header: drag it to move the box. */
	GtkWidget *header = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 4);
	GtkWidget *title = gtk_label_new("⠿ Penguini");
	gtk_label_set_xalign(GTK_LABEL(title), 0);
	gtk_box_pack_start(GTK_BOX(header), drag_handle(title, &move_drag),
		TRUE, TRUE, 0);
	GtkWidget *close = gtk_button_new_with_label("×");
	gtk_button_set_relief(GTK_BUTTON(close), GTK_RELIEF_NONE);
	g_signal_connect_swapped(close, "clicked",
		G_CALLBACK(gtk_widget_destroy), window);
	gtk_box_pack_end(GTK_BOX(header), close, FALSE, FALSE, 0);
	gtk_box_pack_start(GTK_BOX(column), header, FALSE, FALSE, 0);

	GtkWidget *view = gtk_text_view_new();
	gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(view), GTK_WRAP_WORD_CHAR);
	g_signal_connect(view, "key-press-event", G_CALLBACK(key_pressed), NULL);
	GtkWidget *scroll = gtk_scrolled_window_new(NULL, NULL);
	gtk_scrolled_window_set_shadow_type(GTK_SCROLLED_WINDOW(scroll),
		GTK_SHADOW_IN);
	gtk_container_add(GTK_CONTAINER(scroll), view);
	gtk_box_pack_start(GTK_BOX(column), scroll, TRUE, TRUE, 0);

	text_view = view;
	input_scroll = scroll;

	/* Plan and activity sit above the input, hidden until there is some. */
	plan_label = gtk_label_new(NULL);
	gtk_label_set_xalign(GTK_LABEL(plan_label), 0);
	gtk_label_set_line_wrap(GTK_LABEL(plan_label), TRUE);
	gtk_label_set_line_wrap_mode(GTK_LABEL(plan_label), PANGO_WRAP_WORD_CHAR);
	gtk_label_set_max_width_chars(GTK_LABEL(plan_label), 30);
	gtk_widget_set_no_show_all(plan_label, TRUE);
	gtk_box_pack_start(GTK_BOX(column), plan_label, FALSE, FALSE, 0);
	gtk_box_reorder_child(GTK_BOX(column), plan_label, 1);

	log_view = gtk_text_view_new();
	gtk_text_view_set_editable(GTK_TEXT_VIEW(log_view), FALSE);
	gtk_text_view_set_cursor_visible(GTK_TEXT_VIEW(log_view), FALSE);
	gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(log_view), GTK_WRAP_WORD_CHAR);
	log_scroll = gtk_scrolled_window_new(NULL, NULL);
	gtk_scrolled_window_set_shadow_type(GTK_SCROLLED_WINDOW(log_scroll),
		GTK_SHADOW_IN);
	gtk_container_add(GTK_CONTAINER(log_scroll), log_view);
	gtk_widget_set_no_show_all(log_scroll, TRUE);
	gtk_box_pack_start(GTK_BOX(column), log_scroll, TRUE, TRUE, 0);
	gtk_box_reorder_child(GTK_BOX(column), log_scroll, 2);

	/* Footer: Send, then the resize grip in the corner. */
	GtkWidget *footer = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 6);
	GtkWidget *grip = drag_handle(gtk_label_new("◢"), &resize_drag);
	gtk_box_pack_end(GTK_BOX(footer), grip, FALSE, FALSE, 0);
	GtkWidget *send = gtk_button_new_with_label("Send");
	send_button = send;
	g_signal_connect(send, "clicked", G_CALLBACK(send_clicked), view);
	gtk_box_pack_end(GTK_BOX(footer), send, FALSE, FALSE, 0);
	mic_button = gtk_button_new_with_label("Speak");
	gtk_widget_set_no_show_all(mic_button, TRUE);
	g_signal_connect(mic_button, "clicked", G_CALLBACK(mic_clicked), NULL);
	gtk_box_pack_start(GTK_BOX(footer), mic_button, FALSE, FALSE, 0);
	gtk_box_pack_start(GTK_BOX(column), footer, FALSE, FALSE, 0);

	gtk_widget_show_all(window);
	gtk_widget_grab_focus(view);
	GIOChannel *input = g_io_channel_unix_new(0);
	g_io_add_watch(input, G_IO_IN | G_IO_HUP, status_received, NULL);
	gtk_main();
	return 0;
}
