/*
 * zenos-xkb-layout — текущая раскладка клавиатуры для панели.
 *
 *   zenos-xkb-layout           напечатать раскладку (например, "RU") и выйти
 *   zenos-xkb-layout --watch   печатать её при каждом переключении
 *   zenos-xkb-layout --next    переключить на следующую
 */
#include <X11/XKBlib.h>
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_LAYOUTS 4 /* больше групп XKB не поддерживает */

struct layouts {
	int count;
	char name[MAX_LAYOUTS][8];
};

/*
 * Свойство _XKB_RULES_NAMES корневого окна хранит пять строк подряд, каждая
 * заканчивается нулём: rules, model, layout, variant, options. Нужна третья,
 * в ней раскладки перечислены через запятую ("us,ru").
 */
static void read_layouts(Display *dpy, struct layouts *out)
{
	Atom prop = XInternAtom(dpy, "_XKB_RULES_NAMES", False), type;
	int format;
	unsigned long len, left;
	unsigned char *data = NULL;

	out->count = 0;
	if (XGetWindowProperty(dpy, DefaultRootWindow(dpy), prop, 0, 1024, False, XA_STRING,
			       &type, &format, &len, &left, &data) != Success)
		return;
	if (data && type == XA_STRING && format == 8) {
		const char *p = (const char *)data, *end = p + len;

		for (int skip = 0; skip < 2 && p < end; skip++)
			p += strnlen(p, (size_t)(end - p)) + 1;
		while (p < end && *p && out->count < MAX_LAYOUTS) {
			char *name = out->name[out->count++];
			size_t n = 0;

			for (; p < end && *p && *p != ','; p++)
				if (n + 1 < sizeof out->name[0])
					name[n++] = (char)toupper((unsigned char)*p);
			name[n] = '\0';
			if (p < end && *p == ',')
				p++;
		}
	}
	if (data)
		XFree(data);
}

static void print_layout(const struct layouts *l, int group)
{
	puts(group < l->count ? l->name[group] : "??");
	fflush(stdout);
}

static int current_group(Display *dpy)
{
	XkbStateRec state;

	XkbGetState(dpy, XkbUseCoreKbd, &state);
	return state.group;
}

static void watch(Display *dpy, int xkb_event)
{
	struct layouts layouts;

	XkbSelectEventDetails(dpy, XkbUseCoreKbd, XkbStateNotify, XkbGroupStateMask,
			      XkbGroupStateMask);
	XSelectInput(dpy, DefaultRootWindow(dpy), PropertyChangeMask);
	read_layouts(dpy, &layouts);
	print_layout(&layouts, current_group(dpy));

	Atom rules = XInternAtom(dpy, "_XKB_RULES_NAMES", False);
	for (;;) {
		XEvent ev;

		XNextEvent(dpy, &ev);
		if (ev.type == xkb_event) {
			const XkbEvent *xkb = (const XkbEvent *)&ev;

			if (xkb->any.xkb_type == XkbStateNotify)
				print_layout(&layouts, xkb->state.group);
		} else if (ev.type == PropertyNotify && ev.xproperty.atom == rules) {
			/* Набор раскладок поменяли через setxkbmap. */
			read_layouts(dpy, &layouts);
			print_layout(&layouts, current_group(dpy));
		}
	}
}

int main(int argc, char **argv)
{
	const char *mode = argc > 1 ? argv[1] : "";
	struct layouts layouts;
	int xkb_event, error, reason, major = XkbMajorVersion, minor = XkbMinorVersion;

	if (argc > 2 || (*mode && strcmp(mode, "--watch") && strcmp(mode, "--next"))) {
		fprintf(stderr, "usage: %s [--watch|--next]\n", argv[0]);
		return 2;
	}

	Display *dpy = XkbOpenDisplay(NULL, &xkb_event, &error, &major, &minor, &reason);
	if (!dpy) {
		fprintf(stderr, "%s: cannot open X display\n", argv[0]);
		return 1;
	}

	if (!strcmp(mode, "--watch"))
		watch(dpy, xkb_event);

	read_layouts(dpy, &layouts);
	if (!strcmp(mode, "--next")) {
		if (layouts.count > 1)
			XkbLockGroup(dpy, XkbUseCoreKbd,
				     (unsigned)(current_group(dpy) + 1) % (unsigned)layouts.count);
	} else {
		print_layout(&layouts, current_group(dpy));
	}
	XCloseDisplay(dpy);
	return 0;
}
