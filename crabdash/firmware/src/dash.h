/* The models and the screens. main.cpp (display) and ../../sim (PC) both use them. */
#pragma once
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DASH_LINE_MAX 700 /* bytes of one line, without the line end */

#define DASH_BAR 40 /* width of the bar on the left, with an icon for each page */

enum { DASH_PAGES = 3 };                  /* the dashboard and two lists */
enum { DASH_RINGS = 2, DASH_METERS = 8 }; /* two rings, then four rows for the PC and two for the server */
enum { DASH_ROWS = 5 };                   /* a list on one screen */
enum { DASH_GREY, DASH_CLAUDE, DASH_PC, DASH_WARNING, DASH_CRITICAL, DASH_COLORS };

typedef struct {
    char name[8];
    int pct; /* 0 to 100, -1 = no data */
    int color;
    char text[24]; /* for a ring: two lines */
} dash_meter_t;

typedef struct {
    char clock[8];
    char date[16];
    dash_meter_t meter[DASH_METERS];
} dash_model_t;

typedef struct {
    int color;
    char text[80]; /* one or two lines, as needed */
    char note[24]; /* two lines */
} dash_row_t;

typedef struct {
    int page; /* the icon that is bright */
    char title[24];
    char corner[16];
    char message[64]; /* in the middle, when there are no rows */
    int rows;
    dash_row_t row[DASH_ROWS];
} dash_list_t;

typedef struct {
    char text[DASH_PAGES][4]; /* the number in the red circle of each icon. Empty: no circle */
} dash_badges_t;

/* These read one line (formats: ../../README.md). A bad line gives false and leaves *out as it was. */
bool dash_parse(const char *line, dash_model_t *out);
bool dash_parse_list(const char *line, dash_list_t *out);
bool dash_parse_badges(const char *line, dash_badges_t *out);
/* Builds the two screens, 320x240. */
void dash_ui_init(void);
/* Shows the dashboard with new values. NULL = the PC is away, so the red circles go too. */
void dash_ui_show(const dash_model_t *model);
/* Shows a list. */
void dash_ui_show_list(const dash_list_t *list);
/* Shows the red circles. They are on each page, because the bar is. */
void dash_ui_show_badges(const dash_badges_t *badges);

#ifdef __cplusplus
}
#endif
