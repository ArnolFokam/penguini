/* penguini-prompt: a small floating box that takes a request from the user.
 * It writes "request <text>" or "stop" lines to stdout. From stdin it reads:
 *   busy          a request is running
 *   idle          it has finished
 *   clear         forget the previous plan; the conversation stays
 *   plan <text>   show this plan, replacing the last one
 *   you <text>    what the user asked
 *   add <text>    more of the reply, in Markdown, as it streams in
 *   action <text> something the agent is doing
 *   note <text>   a message from the app, such as why it stopped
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
#define BAR_WIDTH 360 /* when minimized */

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
/* Minimized, only the header shows: what is happening, and Stop. */
static gboolean minimized;
static GtkWidget *body, *title_label, *status_label, *header_stop, *minimize_button;
static int full_width, full_height;
static char *step; /* the plan's current step, if there is a plan */
static gboolean finished; /* a request ended while minimized */

static void update_header(void) {
	/* The minimized bar needs the room for the status. */
	gtk_label_set_text(GTK_LABEL(title_label),
		minimized ? "⠿" : "⠿ Penguini");
	gtk_label_set_text(GTK_LABEL(status_label),
		!minimized ? "" :
		busy ? (step ? step : "Working…") :
		finished ? "Finished: open to read" : "Ready");
	gtk_widget_set_visible(header_stop, minimized && busy);
}

/* Resize, keeping the right edge and so the buttons where they are. */
static void resize_from_right(GtkWindow *window, int width, int height) {
	int x, y, old_width, old_height;
	gtk_window_get_position(window, &x, &y);
	gtk_window_get_size(window, &old_width, &old_height);
	gtk_window_move(window, MAX(0, x + old_width - width), y);
	gtk_window_resize(window, width, height);
}

static void stop_clicked(GtkButton *button, gpointer data) {
	(void)button;
	(void)data;
	puts("stop");
	fflush(stdout);
}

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
	if (minimized) {
		full_height = MAX(full_height, 380);
	} else {
		gtk_window_resize(window, width, MAX(height, 380));
	}
}

static void toggle_minimized(GtkButton *button, GtkWindow *window) {
	/* The Done button is about to disappear, so finish the recording. */
	if (recording) {
		mic_clicked(GTK_BUTTON(mic_button), NULL);
	}
	minimized = !minimized;
	finished = FALSE;
	gtk_button_set_label(button, minimized ? "□" : "–");
	gtk_widget_set_tooltip_text(GTK_WIDGET(button),
		minimized ? "Restore" : "Minimize");
	if (minimized) {
		gtk_window_get_size(window, &full_width, &full_height);
	}
	gtk_widget_set_visible(body, !minimized);
	update_header();
	resize_from_right(window, minimized ? BAR_WIDTH : full_width,
		minimized ? 1 : full_height); /* 1: as low as the header allows */
	if (!minimized && !busy) {
		gtk_widget_grab_focus(text_view);
	}
}

/* The reply being streamed: its Markdown so far, and where it is shown. */
static GString *reply;
static GtkTextMark *reply_start;

static GtkTextBuffer *log_buffer(void) {
	return gtk_text_view_get_buffer(GTK_TEXT_VIEW(log_view));
}

static void put(const char *text, int length, const char *tag) {
	GtkTextIter end;
	gtk_text_buffer_get_end_iter(log_buffer(), &end);
	if (tag) {
		gtk_text_buffer_insert_with_tags_by_name(log_buffer(), &end, text,
			length, tag, NULL);
	} else {
		gtk_text_buffer_insert(log_buffer(), &end, text, length);
	}
}

/* Follow the newest line. */
static void follow(void) {
	GtkTextIter end;
	gtk_text_buffer_get_end_iter(log_buffer(), &end);
	GtkTextMark *mark =
		gtk_text_buffer_create_mark(log_buffer(), NULL, &end, FALSE);
	gtk_text_view_scroll_mark_onscreen(GTK_TEXT_VIEW(log_view), mark);
	gtk_text_buffer_delete_mark(log_buffer(), mark);
}

static void new_line(void) {
	if (gtk_text_buffer_get_char_count(log_buffer()) > 0) {
		put("\n", 1, NULL);
	}
}

/* The Markdown a short reply uses: headings, bullets, **bold** and `code`.
 * A marker stays as typed until its closing one has arrived. */
static void render_line(const char *line) {
	if (*line == '#') {
		line += strspn(line, "#");
		put(line + strspn(line, " "), -1, "bold");
		return;
	}
	const char *item = line + strspn(line, " ");
	if ((*item == '-' || *item == '*') && item[1] == ' ') {
		put(line, item - line, NULL);
		put("• ", -1, NULL);
		line = item + 2;
	}
	const char *plain = line;
	while (*line) {
		const char *marker = g_str_has_prefix(line, "**") ? "**" :
			*line == '`' ? "`" : NULL;
		const char *close =
			marker ? strstr(line + strlen(marker), marker) : NULL;
		if (!close) {
			line++;
			continue;
		}
		put(plain, line - plain, NULL);
		line += strlen(marker);
		put(line, close - line, *marker == '`' ? "code" : "bold");
		line = plain = close + strlen(marker);
	}
	put(plain, -1, NULL);
}

static void end_reply(void) {
	if (reply_start) {
		gtk_text_buffer_delete_mark(log_buffer(), reply_start);
		reply_start = NULL;
	}
	g_string_truncate(reply, 0);
}

/* Add to the reply, and draw it again from its start. */
static void add_reply(const char *text) {
	if (!reply_start) {
		text += strspn(text, "\n");
		if (*text == '\0') {
			return;
		}
		expand();
		new_line();
		GtkTextIter end;
		gtk_text_buffer_get_end_iter(log_buffer(), &end);
		reply_start =
			gtk_text_buffer_create_mark(log_buffer(), NULL, &end, TRUE);
	}
	g_string_append(reply, text);
	GtkTextIter start, end;
	gtk_text_buffer_get_iter_at_mark(log_buffer(), &start, reply_start);
	gtk_text_buffer_get_end_iter(log_buffer(), &end);
	gtk_text_buffer_delete(log_buffer(), &start, &end);

	char *shown = g_strchomp(g_strdup(reply->str));
	char **lines = g_strsplit(shown, "\n", -1);
	for (int i = 0; lines[i]; i++) {
		if (i > 0) {
			put("\n", 1, NULL);
		}
		render_line(lines[i]);
	}
	g_strfreev(lines);
	g_free(shown);
	follow();
}

/* A line or paragraph of its own, in the given style. */
static void add_block(const char *text, const char *tag) {
	end_reply();
	expand();
	new_line();
	put(text, -1, tag);
	follow();
}

static void style_log(void) {
	GtkTextBuffer *buffer = log_buffer();
	reply = g_string_new(NULL);
	gtk_text_buffer_create_tag(buffer, "you", "weight", PANGO_WEIGHT_BOLD,
		"pixels-above-lines", 12, "pixels-below-lines", 4, NULL);
	gtk_text_buffer_create_tag(buffer, "action", "foreground", "#77767b",
		"scale", 0.9, "left-margin", 20, NULL);
	gtk_text_buffer_create_tag(buffer, "note", "foreground", "#77767b",
		"style", PANGO_STYLE_ITALIC, "pixels-above-lines", 6, NULL);
	gtk_text_buffer_create_tag(buffer, "bold", "weight", PANGO_WEIGHT_BOLD,
		NULL);
	gtk_text_buffer_create_tag(buffer, "code", "family", "monospace", NULL);
}

static void set_busy(gboolean value) {
	busy = value;
	gtk_widget_set_sensitive(text_view, !busy);
	gtk_button_set_label(GTK_BUTTON(send_button), busy ? "Stop" : "Send");
	gtk_widget_set_sensitive(mic_button, !busy || recording);
	finished = minimized && !busy;
	update_header();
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
		g_clear_pointer(&step, g_free);
		update_header();
		end_reply();
	} else if (g_str_has_prefix(line, "plan ")) {
		char *text = g_strcompress(line + 5);
		expand();
		gtk_label_set_text(GTK_LABEL(plan_label), text);
		gtk_widget_show(plan_label);
		g_clear_pointer(&step, g_free);
		const char *current = strstr(text, "▶ ");
		if (current) {
			current += strlen("▶ ");
			step = g_strndup(current, strcspn(current, "\n"));
		}
		update_header();
		g_free(text);
	} else if (g_str_has_prefix(line, "add ")) {
		char *text = g_strcompress(line + 4);
		add_reply(text);
		g_free(text);
	} else if (g_str_has_prefix(line, "you ")) {
		char *text = g_strcompress(line + 4);
		add_block(text, "you");
		g_free(text);
	} else if (g_str_has_prefix(line, "action ")) {
		char *text = g_strcompress(line + 7);
		add_block(text, "action");
		g_free(text);
	} else if (g_str_has_prefix(line, "note ")) {
		char *text = g_strcompress(line + 5);
		add_block(text, "note");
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
	GtkWidget *title = title_label = gtk_label_new("⠿ Penguini");
	gtk_label_set_xalign(GTK_LABEL(title), 0);
	status_label = gtk_label_new(NULL);
	gtk_label_set_xalign(GTK_LABEL(status_label), 0);
	gtk_label_set_ellipsize(GTK_LABEL(status_label), PANGO_ELLIPSIZE_END);
	gtk_label_set_max_width_chars(GTK_LABEL(status_label), 1);
	GtkWidget *names = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 10);
	gtk_box_pack_start(GTK_BOX(names), title, FALSE, FALSE, 0);
	gtk_box_pack_start(GTK_BOX(names), status_label, TRUE, TRUE, 0);
	gtk_box_pack_start(GTK_BOX(header), drag_handle(names, &move_drag),
		TRUE, TRUE, 0);
	GtkWidget *close = gtk_button_new_with_label("×");
	gtk_button_set_relief(GTK_BUTTON(close), GTK_RELIEF_NONE);
	g_signal_connect_swapped(close, "clicked",
		G_CALLBACK(gtk_widget_destroy), window);
	gtk_box_pack_end(GTK_BOX(header), close, FALSE, FALSE, 0);
	minimize_button = gtk_button_new_with_label("–");
	gtk_button_set_relief(GTK_BUTTON(minimize_button), GTK_RELIEF_NONE);
	gtk_widget_set_tooltip_text(minimize_button, "Minimize");
	g_signal_connect(minimize_button, "clicked",
		G_CALLBACK(toggle_minimized), window);
	gtk_box_pack_end(GTK_BOX(header), minimize_button, FALSE, FALSE, 0);
	header_stop = gtk_button_new_with_label("Stop");
	gtk_widget_set_no_show_all(header_stop, TRUE);
	g_signal_connect(header_stop, "clicked", G_CALLBACK(stop_clicked), NULL);
	gtk_box_pack_end(GTK_BOX(header), header_stop, FALSE, FALSE, 0);
	gtk_box_pack_start(GTK_BOX(column), header, FALSE, FALSE, 0);

	body = gtk_box_new(GTK_ORIENTATION_VERTICAL, 4);
	gtk_box_pack_start(GTK_BOX(column), body, TRUE, TRUE, 0);

	GtkWidget *view = gtk_text_view_new();
	gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(view), GTK_WRAP_WORD_CHAR);
	g_signal_connect(view, "key-press-event", G_CALLBACK(key_pressed), NULL);
	GtkWidget *scroll = gtk_scrolled_window_new(NULL, NULL);
	gtk_scrolled_window_set_shadow_type(GTK_SCROLLED_WINDOW(scroll),
		GTK_SHADOW_IN);
	gtk_container_add(GTK_CONTAINER(scroll), view);
	gtk_box_pack_start(GTK_BOX(body), scroll, TRUE, TRUE, 0);

	text_view = view;
	input_scroll = scroll;

	/* Plan and activity sit above the input, hidden until there is some. */
	plan_label = gtk_label_new(NULL);
	gtk_label_set_xalign(GTK_LABEL(plan_label), 0);
	gtk_label_set_line_wrap(GTK_LABEL(plan_label), TRUE);
	gtk_label_set_line_wrap_mode(GTK_LABEL(plan_label), PANGO_WRAP_WORD_CHAR);
	gtk_label_set_max_width_chars(GTK_LABEL(plan_label), 30);
	gtk_widget_set_no_show_all(plan_label, TRUE);
	gtk_box_pack_start(GTK_BOX(body), plan_label, FALSE, FALSE, 0);
	gtk_box_reorder_child(GTK_BOX(body), plan_label, 0);

	log_view = gtk_text_view_new();
	gtk_text_view_set_editable(GTK_TEXT_VIEW(log_view), FALSE);
	gtk_text_view_set_cursor_visible(GTK_TEXT_VIEW(log_view), FALSE);
	gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(log_view), GTK_WRAP_WORD_CHAR);
	gtk_text_view_set_left_margin(GTK_TEXT_VIEW(log_view), 8);
	gtk_text_view_set_right_margin(GTK_TEXT_VIEW(log_view), 8);
	style_log();
	log_scroll = gtk_scrolled_window_new(NULL, NULL);
	gtk_scrolled_window_set_shadow_type(GTK_SCROLLED_WINDOW(log_scroll),
		GTK_SHADOW_IN);
	gtk_container_add(GTK_CONTAINER(log_scroll), log_view);
	gtk_widget_set_no_show_all(log_scroll, TRUE);
	gtk_box_pack_start(GTK_BOX(body), log_scroll, TRUE, TRUE, 0);
	gtk_box_reorder_child(GTK_BOX(body), log_scroll, 1);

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
	gtk_box_pack_start(GTK_BOX(body), footer, FALSE, FALSE, 0);

	gtk_widget_show_all(window);
	gtk_widget_grab_focus(view);
	GIOChannel *input = g_io_channel_unix_new(0);
	g_io_add_watch(input, G_IO_IN | G_IO_HUP, status_received, NULL);
	gtk_main();
	return 0;
}
