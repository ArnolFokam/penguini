/* penguini-ghost: a translucent "phantom" cursor showing where the agent is
 * about to act.
 *
 * It cannot be click-through: on GNOME 42 an XWayland window swallows clicks
 * meant for a native Wayland window under it, whatever its input shape. So it
 * sits just below and right of the point, never on it.
 *
 * It starts in the middle of the primary monitor. It reads lines from stdin:
 * "<x> <y>" (X screen pixels) to glide there, "hide" and "show". It exits when
 * stdin closes. */
#include <gtk/gtk.h>
#include <stdio.h>

#define WIDTH 21	/* window size, in GTK units: just the arrow */
#define HEIGHT 32
#define GAP 2		/* from the point to the window's corner */
#define GLIDE_US 350000

static GtkWidget *window;
static double from_x, from_y, to_x, to_y, at_x, at_y;
static gint64 glide_start;
static guint glide_timer;
static gboolean hidden;

static gboolean draw(GtkWidget *widget, cairo_t *cr, gpointer data) {
	(void)widget;
	(void)data;
	cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
	cairo_set_source_rgba(cr, 0, 0, 0, 0);
	cairo_paint(cr);
	cairo_set_operator(cr, CAIRO_OPERATOR_OVER);

	static const double shape[][2] = {
		{0, 0}, {0, 26}, {6, 20}, {10, 30}, {15, 28}, {11, 18}, {19, 18}};
	cairo_move_to(cr, 1, 1);
	for (size_t i = 1; i < G_N_ELEMENTS(shape); i++) {
		cairo_line_to(cr, 1 + shape[i][0], 1 + shape[i][1]);
	}
	cairo_close_path(cr);
	cairo_set_source_rgba(cr, 1.0, 0.55, 0.0, 0.7);
	cairo_fill_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.9);
	cairo_set_line_width(cr, 1.5);
	cairo_stroke(cr);
	return TRUE;
}

static void place(void) {
	int scale = gtk_widget_get_scale_factor(window);
	gtk_window_move(GTK_WINDOW(window),
		(int)(at_x / scale) + GAP, (int)(at_y / scale) + GAP);
}

static gboolean glide(gpointer data) {
	(void)data;
	double t = (g_get_monotonic_time() - glide_start) / (double)GLIDE_US;
	t = MIN(t, 1.0);
	double eased = t * t * (3 - 2 * t);
	at_x = from_x + (to_x - from_x) * eased;
	at_y = from_y + (to_y - from_y) * eased;
	place();
	if (t < 1.0) {
		return G_SOURCE_CONTINUE;
	}
	glide_timer = 0;
	return G_SOURCE_REMOVE;
}

static void go_to(double x, double y) {
	to_x = x;
	to_y = y;
	/* The first time, appear in place rather than fly in from a corner. */
	gboolean first = glide_start == 0;
	from_x = first ? x : at_x;
	from_y = first ? y : at_y;
	glide_start = g_get_monotonic_time();
	if (!glide_timer) {
		glide_timer = g_timeout_add(15, glide, NULL);
	}
	if (first) {
		at_x = x;
		at_y = y;
		place();
	}
	if (!hidden) {
		gtk_widget_show(window);
	}
}

static gboolean input(GIOChannel *channel, GIOCondition condition,
		gpointer data) {
	(void)condition;
	(void)data;
	char *line = NULL;
	if (g_io_channel_read_line(channel, &line, NULL, NULL, NULL)
			!= G_IO_STATUS_NORMAL) {
		gtk_main_quit();
		return G_SOURCE_REMOVE;
	}
	double x, y;
	if (sscanf(line, "%lf %lf", &x, &y) == 2) {
		go_to(x, y);
	} else if (g_str_has_prefix(line, "hide")) {
		hidden = TRUE;
		gtk_widget_hide(window);
	} else if (g_str_has_prefix(line, "show")) {
		hidden = FALSE;
		gtk_widget_show(window);
		place();
	}
	g_free(line);
	return G_SOURCE_CONTINUE;
}

int main(int argc, char **argv) {
	gdk_set_allowed_backends("x11");
	gtk_init(&argc, &argv);

	/* A popup stays above other windows and never takes focus. */
	window = gtk_window_new(GTK_WINDOW_POPUP);
	gtk_window_set_title(GTK_WINDOW(window), "Penguini ghost");
	gtk_window_set_default_size(GTK_WINDOW(window), WIDTH, HEIGHT);
	gtk_widget_set_app_paintable(window, TRUE);
	GdkVisual *visual =
		gdk_screen_get_rgba_visual(gtk_widget_get_screen(window));
	if (visual != NULL) {
		gtk_widget_set_visual(window, visual);
	}
	g_signal_connect(window, "draw", G_CALLBACK(draw), NULL);

	gtk_widget_realize(window);

	GdkDisplay *display = gdk_display_get_default();
	GdkMonitor *monitor = gdk_display_get_primary_monitor(display);
	if (monitor == NULL) {
		monitor = gdk_display_get_monitor(display, 0);
	}
	GdkRectangle area;
	gdk_monitor_get_geometry(monitor, &area);
	int scale = gdk_monitor_get_scale_factor(monitor);
	go_to((area.x + area.width / 2) * scale, (area.y + area.height / 2) * scale);

	GIOChannel *channel = g_io_channel_unix_new(0);
	g_io_add_watch(channel, G_IO_IN | G_IO_HUP, input, NULL);
	gtk_main();
	return 0;
}
