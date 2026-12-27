/* The CrabDash screen: two rings for Claude, the crab and the clock between them, four bars for the PC.
 * The colours and the crab come from ClawPal by MinimalPulse (GPL-3.0). */
#include "dash.h"
#include <stdlib.h>
#include <string.h>
#include "lvgl.h"
#include "../../../firmware/main/assets/buddy_mascot.h"

/* ClawPal's "crab" theme (themes/themes.json) and its Claude colour. The blue keeps the PC apart from Claude. */
#define BG 0x101010
#define CARD 0x191919
#define TEXT 0xF5F1EB
#define MUTED 0xB1A9A0
static const uint32_t colors[DASH_COLORS] = {
    [DASH_GREY] = MUTED, [DASH_CLAUDE] = 0xDE7656, [DASH_PC] = 0x4A9BC8, [DASH_WARNING] = 0xFBB315, [DASH_CRITICAL] = 0xE5484D,
};

#define CRAB_PX 48
#define PALETTE_BYTES 64

static const dash_model_t waiting = {
    .clock = "--:--",
    .date = "Waiting for PC",
    .mood = DASH_NO_NEWS,
    .meter = {{"Claude", -1, DASH_GREY, ""}, {"Week", -1, DASH_GREY, ""}, {"CPU", -1, DASH_PC, ""},
              {"RAM", -1, DASH_PC, ""}, {"GPU", -1, DASH_PC, ""}, {"Disk", -1, DASH_PC, ""}},
};

static struct { lv_obj_t *name, *meter, *pct, *text; } ui[DASH_METERS];
static lv_obj_t *clock_label, *date_label, *crab;
static buddy_mascot_state_t crab_state = BUDDY_MASCOT_SLEEPING;

bool dash_parse(const char *line, dash_model_t *out)
{
    enum { FIELDS = 4 + 4 * DASH_METERS + 1 };
    char buf[DASH_LINE_MAX + 1];
    char *field[FIELDS], *p = buf;
    int n = 0;
    if (strlen(line) > DASH_LINE_MAX) return false;
    strcpy(buf, line);
    while (p && n < FIELDS) {
        field[n++] = p;
        p = strchr(p, '|');
        if (p) *p++ = 0;
    }
    if (p || n != FIELDS || strcmp(field[0], "CD1") || strcmp(field[FIELDS - 1], "END")) return false;
    lv_snprintf(out->clock, sizeof out->clock, "%s", field[1]);
    lv_snprintf(out->date, sizeof out->date, "%s", field[2]);
    out->mood = LV_CLAMP(0, atoi(field[3]), DASH_MOODS - 1);
    for (int i = 0; i < DASH_METERS; i++) {
        dash_meter_t *m = &out->meter[i];
        char **f = &field[4 + 4 * i];
        lv_snprintf(m->name, sizeof m->name, "%s", f[0]);
        m->pct = LV_CLAMP(-1, atoi(f[1]), 100);
        m->color = LV_CLAMP(0, atoi(f[2]), DASH_COLORS - 1);
        lv_snprintf(m->text, sizeof m->text, "%s", f[3]);
        if ((p = strchr(m->text, '~'))) *p = '\n';
    }
    return true;
}

/* The crab at twice its size, pixel for pixel. LVGL 8 cannot zoom a picture with a palette. */
static void crab_tick(lv_timer_t *timer)
{
    static uint8_t pixels[PALETTE_BYTES + 2 * CRAB_PX * CRAB_PX];
    static const lv_img_dsc_t picture = {
        .header = {.cf = LV_IMG_CF_INDEXED_4BIT, .w = 2 * CRAB_PX, .h = 2 * CRAB_PX},
        .data_size = sizeof pixels,
        .data = pixels,
    };
    static const uint8_t *shown;
    static int frame;
    (void)timer;
    frame = (frame + 1) % BUDDY_MASCOT_FRAME_COUNT;
    const uint8_t *src = buddy_mascot_frames[crab_state][frame].data;
    if (src == shown) return; /* many frames share one picture */
    shown = src;
    memcpy(pixels, src, PALETTE_BYTES);
    src += PALETTE_BYTES;
    for (uint8_t *row = pixels + PALETTE_BYTES; row < pixels + sizeof pixels; row += 2 * CRAB_PX) {
        for (int x = 0; x < CRAB_PX / 2; x++, src++) { /* two pixels in each byte */
            row[2 * x] = (*src >> 4) * 0x11;
            row[2 * x + 1] = (*src & 15) * 0x11;
        }
        memcpy(row + CRAB_PX, row, CRAB_PX);
    }
    lv_img_set_src(crab, &picture);
    lv_obj_invalidate(crab);
}

static lv_obj_t *label(lv_obj_t *parent, const lv_font_t *font, uint32_t color)
{
    lv_obj_t *obj = lv_label_create(parent);
    lv_obj_set_style_text_font(obj, font, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    return obj;
}

/* The top half has three columns, 107 px each. */
static void column(lv_obj_t *text, lv_coord_t x, lv_coord_t y)
{
    lv_obj_set_pos(text, x, y);
    lv_obj_set_width(text, 106);
    lv_obj_set_style_text_align(text, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(text, LV_LABEL_LONG_CLIP);
}

static void ring(int i, lv_coord_t x)
{
    lv_obj_t *arc = ui[i].meter = lv_arc_create(lv_scr_act());
    lv_obj_remove_style(arc, NULL, LV_PART_KNOB);
    lv_obj_clear_flag(arc, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(arc, x, 3);
    lv_obj_set_size(arc, 100, 100);
    lv_arc_set_rotation(arc, 135);
    lv_arc_set_bg_angles(arc, 0, 270);
    lv_obj_set_style_arc_width(arc, 9, 0);
    lv_obj_set_style_arc_width(arc, 9, LV_PART_INDICATOR);
    lv_obj_set_style_arc_opa(arc, LV_OPA_30, 0);
    ui[i].pct = label(arc, &lv_font_montserrat_24, TEXT);
    lv_obj_align(ui[i].pct, LV_ALIGN_CENTER, 0, -7);
    ui[i].name = label(arc, &lv_font_montserrat_14, MUTED);
    lv_obj_align(ui[i].name, LV_ALIGN_CENTER, 0, 16);
    ui[i].text = label(lv_scr_act(), &lv_font_montserrat_14, TEXT); /* the first line is in the gap of the ring */
    column(ui[i].text, x - 3, 88);
}

static void bar(int i, lv_obj_t *card)
{
    lv_coord_t y = 13 + 26 * (i - DASH_RINGS) - 54;
    ui[i].name = label(card, &lv_font_montserrat_16, TEXT);
    lv_obj_align(ui[i].name, LV_ALIGN_LEFT_MID, 10, y);
    lv_obj_t *obj = ui[i].meter = lv_bar_create(card);
    lv_obj_set_size(obj, 94, 8);
    lv_obj_align(obj, LV_ALIGN_LEFT_MID, 55, y);
    lv_obj_set_style_radius(obj, 4, 0);
    lv_obj_set_style_radius(obj, 4, LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(obj, LV_OPA_30, 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, LV_PART_INDICATOR);
    ui[i].pct = label(card, &lv_font_montserrat_20, TEXT);
    lv_obj_align(ui[i].pct, LV_ALIGN_RIGHT_MID, -104, y);
    ui[i].text = label(card, &lv_font_montserrat_14, MUTED);
    lv_obj_align(ui[i].text, LV_ALIGN_RIGHT_MID, -10, y);
}

static void show_meter(int i, const dash_meter_t *m)
{
    lv_obj_t *obj = ui[i].meter;
    lv_color_t color = lv_color_hex(colors[m->color]);
    if (i < DASH_RINGS) {
        lv_arc_set_value(obj, LV_MAX(m->pct, 0));
        lv_obj_set_style_arc_color(obj, color, 0);
        lv_obj_set_style_arc_color(obj, color, LV_PART_INDICATOR);
    } else {
        lv_bar_set_value(obj, LV_MAX(m->pct, 0), LV_ANIM_ON);
        lv_obj_set_style_bg_color(obj, color, 0);
        lv_obj_set_style_bg_color(obj, color, LV_PART_INDICATOR);
    }
    lv_label_set_text(ui[i].name, m->name);
    if (m->pct < 0) lv_label_set_text(ui[i].pct, "--");
    else lv_label_set_text_fmt(ui[i].pct, "%d%%", m->pct);
    lv_obj_set_style_text_color(ui[i].pct, lv_color_hex(m->pct < 0 ? MUTED : TEXT), 0);
    lv_label_set_text(ui[i].text, m->text);
}

void dash_ui_show(const dash_model_t *model)
{
    static const buddy_mascot_state_t states[DASH_MOODS] = {
        [DASH_IDLE] = BUDDY_MASCOT_IDLE,
        [DASH_WORKING] = BUDDY_MASCOT_TYPING,
        [DASH_ALERT] = BUDDY_MASCOT_RAINY,
        [DASH_NO_NEWS] = BUDDY_MASCOT_SLEEPING,
    };
    if (!model) model = &waiting;
    crab_state = states[model->mood];
    lv_label_set_text(clock_label, model->clock);
    lv_label_set_text(date_label, model->date);
    for (int i = 0; i < DASH_METERS; i++) show_meter(i, &model->meter[i]);
}

void dash_ui_init(void)
{
    lv_obj_t *screen = lv_scr_act();
    lv_obj_set_style_bg_color(screen, lv_color_hex(BG), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    lv_obj_clear_flag(screen, LV_OBJ_FLAG_SCROLLABLE);

    ring(0, 4);
    ring(1, 216);
    crab = lv_img_create(screen);
    lv_obj_align(crab, LV_ALIGN_TOP_MID, 0, -8);
    clock_label = label(screen, &lv_font_montserrat_24, TEXT);
    column(clock_label, 107, 80);
    date_label = label(screen, &lv_font_montserrat_14, MUTED);
    column(date_label, 107, 108);

    lv_obj_t *card = lv_obj_create(screen);
    lv_obj_remove_style_all(card);
    lv_obj_set_pos(card, 4, 127);
    lv_obj_set_size(card, 312, 109);
    lv_obj_set_style_radius(card, 12, 0);
    lv_obj_set_style_bg_color(card, lv_color_hex(CARD), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    for (int i = DASH_RINGS; i < DASH_METERS; i++) bar(i, card);

    lv_timer_create(crab_tick, BUDDY_MASCOT_FRAME_MS, NULL);
    dash_ui_show(NULL);
}
