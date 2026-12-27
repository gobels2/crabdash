/* The model and the screen. main.cpp (display) and ../../sim (PC) both use them. */
#pragma once
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DASH_LINE_MAX 200 /* bytes of one line, without the line end */

enum { DASH_5H, DASH_WEEK, DASH_CPU, DASH_RAM, DASH_GPU, DASH_DISK, DASH_METERS };
enum { DASH_IDLE, DASH_WORKING, DASH_ALERT, DASH_NO_NEWS, DASH_MOODS };

typedef struct {
    int pct; /* 0 to 100, -1 = no data */
    char text[24];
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
