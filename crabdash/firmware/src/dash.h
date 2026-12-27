/* The models and the screens. main.cpp (display) and ../../sim (PC) both use them. */
#pragma once
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DASH_LINE_MAX 700 /* bytes of one line, without the line end */

enum { DASH_RINGS = 2, DASH_METERS = 6 }; /* two rings, then four bars */
enum { DASH_ROWS = 5 };                   /* a list on one screen */
enum { DASH_GREY, DASH_CLAUDE, DASH_PC, DASH_WARNING, DASH_CRITICAL, DASH_COLORS };
enum { DASH_IDLE, DASH_WORKING, DASH_ALERT, DASH_NO_NEWS, DASH_MOODS };

typedef struct {
    char name[8];
    int pct; /* 0 to 100, -1 = no data */
    int color;
    char text[24]; /* for a ring: two lines */
} dash_meter_t;

typedef struct {
    char clock[8];
    char date[16];
    int mood;
    dash_meter_t meter[DASH_METERS];
} dash_model_t;

typedef struct {
    int color;
    char text[80]; /* one or two lines, as needed */
    char note[24]; /* two lines */
} dash_row_t;

typedef struct {
    char title[24];
    char corner[16];
    char message[64]; /* in the middle, when there are no rows */
    int rows;
    dash_row_t row[DASH_ROWS];
} dash_list_t;

/* These read one line (formats: ../../README.md). A bad line gives false and leaves *out as it was. */
bool dash_parse(const char *line, dash_model_t *out);
bool dash_parse_list(const char *line, dash_list_t *out);
/* Builds the two screens, 320x240. */
void dash_ui_init(void);
/* Shows the dashboard with new values. NULL = the PC is away. */
void dash_ui_show(const dash_model_t *model);
/* Shows a list. */
void dash_ui_show_list(const dash_list_t *list);

#ifdef __cplusplus
}
#endif
