/* The model and the screen. main.cpp (display) and ../../sim (PC) both use them. */
#pragma once
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DASH_LINE_MAX 255 /* bytes of one line, without the line end */

enum { DASH_RINGS = 2, DASH_METERS = 6 }; /* two rings, then four bars */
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

/* Reads one line (format: ../../README.md). A bad line gives false and leaves *out as it was. */
bool dash_parse(const char *line, dash_model_t *out);
/* Builds the screen, 320x240. */
void dash_ui_init(void);
/* Shows new values. NULL = the PC is away. */
void dash_ui_show(const dash_model_t *model);

#ifdef __cplusplus
}
#endif
