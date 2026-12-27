/* The CrabDash screen: Claude's two limits as rings, the PC as four bars, the crab and the clock between them.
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
#define CLAUDE 0xDE7656
#define PC 0x4A9BC8
#define WARNING 0xFBB315
#define CRITICAL 0xE5484D
#define WARNING_PCT 85
#define CRITICAL_PCT 95

#define CRAB_PX 48
#define PALETTE_BYTES 64

static struct { lv_obj_t *meter, *pct, *text, *resets; } ui[DASH_METERS];
static lv_obj_t *clock_label, *date_label, *crab;
static buddy_mascot_state_t crab_state = BUDDY_MASCOT_SLEEPING;

bool dash_parse(const char *line, dash_model_t *out)
{
    enum { FIELDS = 4 + 2 * DASH_METERS + 1 };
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
        out->meter[i].pct = LV_CLAMP(-1, atoi(field[4 + 2 * i]), 100);
        lv_snprintf(out->meter[i].text, sizeof out->meter[i].text, "%s", field[5 + 2 * i]);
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

static lv_obj_t *label(lv_obj_t *parent, const lv_font_t *font, uint32_t color, const char *text)
{
    lv_obj_t *obj = lv_label_create(parent);
    lv_obj_set_style_text_font(obj, font, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    lv_label_set_text(obj, text);
    return obj;
}

/* The three columns of the top half are 107 px wide. */
static void column(lv_obj_t *text, lv_coord_t x, lv_coord_t y)
{
    lv_obj_set_pos(text, x, y);
    lv_obj_set_width(text, 106);
    lv_obj_set_style_text_align(text, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(text, LV_LABEL_LONG_CLIP);
}

static void ring(int i, const char *name, lv_coord_t x)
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
    ui[i].pct = label(arc, &lv_font_montserrat_24, TEXT, "--");
    lv_obj_align(ui[i].pct, LV_ALIGN_CENTER, 0, -7);
    lv_obj_align(label(arc, &lv_font_montserrat_14, MUTED, name), LV_ALIGN_CENTER, 0, 16);
    ui[i].resets = label(arc, &lv_font_montserrat_14, MUTED, "resets");
    lv_obj_align(ui[i].resets, LV_ALIGN_BOTTOM_MID, 0, 0);
    ui[i].text = label(lv_scr_act(), &lv_font_montserrat_14, TEXT, "");
    column(ui[i].text, x - 3, 104);
}

static void row(int i, const char *name, lv_obj_t *card)
{
    lv_coord_t y = 13 + 26 * (i - DASH_CPU) - 54;
    lv_obj_align(label(card, &lv_font_montserrat_16, TEXT, name), LV_ALIGN_LEFT_MID, 10, y);
    lv_obj_t *bar = ui[i].meter = lv_bar_create(card);
    lv_obj_set_size(bar, 94, 8);
    lv_obj_align(bar, LV_ALIGN_LEFT_MID, 55, y);
    lv_obj_set_style_radius(bar, 4, 0);
    lv_obj_set_style_radius(bar, 4, LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(bar, LV_OPA_30, 0);
    lv_obj_set_style_bg_opa(bar, LV_OPA_COVER, LV_PART_INDICATOR);
    ui[i].pct = label(card, &lv_font_montserrat_20, TEXT, "--");
    lv_obj_align(ui[i].pct, LV_ALIGN_RIGHT_MID, -104, y);
    ui[i].text = label(card, &lv_font_montserrat_14, MUTED, "");
    lv_obj_align(ui[i].text, LV_ALIGN_RIGHT_MID, -10, y);
}

static void show_meter(int i, int pct, const char *text, uint32_t text_color)
{
    lv_obj_t *meter = ui[i].meter;
    bool claude = i <= DASH_WEEK;
    lv_color_t color = lv_color_hex(pct >= CRITICAL_PCT ? CRITICAL : pct >= WARNING_PCT ? WARNING : claude ? CLAUDE : PC);
    if (claude) {
        lv_arc_set_value(meter, LV_MAX(pct, 0));
        lv_obj_set_style_arc_color(meter, color, 0);
        lv_obj_set_style_arc_color(meter, color, LV_PART_INDICATOR);
        if (pct < 0) lv_obj_add_flag(ui[i].resets, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_clear_flag(ui[i].resets, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_bar_set_value(meter, LV_MAX(pct, 0), LV_ANIM_ON);
        lv_obj_set_style_bg_color(meter, color, 0);
        lv_obj_set_style_bg_color(meter, color, LV_PART_INDICATOR);
    }
    if (pct < 0) lv_label_set_text_static(ui[i].pct, "--");
    else lv_label_set_text_fmt(ui[i].pct, "%d%%", pct);
    lv_obj_set_style_text_color(ui[i].pct, lv_color_hex(pct < 0 ? MUTED : text_color), 0);
    lv_label_set_text(ui[i].text, text);
}

void dash_ui_show(const dash_model_t *model)
{
    static const buddy_mascot_state_t states[DASH_MOODS] = {
        [DASH_IDLE] = BUDDY_MASCOT_IDLE,
        [DASH_WORKING] = BUDDY_MASCOT_TYPING,
        [DASH_ALERT] = BUDDY_MASCOT_RAINY,
        [DASH_NO_NEWS] = BUDDY_MASCOT_SLEEPING,
    };
    crab_state = model ? states[model->mood] : BUDDY_MASCOT_SLEEPING;
    lv_label_set_text(clock_label, model ? model->clock : "--:--");
    lv_label_set_text(date_label, model ? model->date : "Waiting for PC");
    for (int i = 0; i < DASH_METERS; i++) {
        bool old = i <= DASH_WEEK && model && model->mood == DASH_NO_NEWS;
        show_meter(i, model ? model->meter[i].pct : -1, model ? model->meter[i].text : "", old ? MUTED : TEXT);
    }
}

void dash_ui_init(void)
{
    lv_obj_t *screen = lv_scr_act();
    lv_obj_set_style_bg_color(screen, lv_color_hex(BG), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    lv_obj_clear_flag(screen, LV_OBJ_FLAG_SCROLLABLE);

    ring(DASH_5H, "5-hour", 4);
    ring(DASH_WEEK, "Weekly", 216);
    crab = lv_img_create(screen);
    lv_obj_align(crab, LV_ALIGN_TOP_MID, 0, -8);
    clock_label = label(screen, &lv_font_montserrat_24, TEXT, "");
    column(clock_label, 107, 80);
    date_label = label(screen, &lv_font_montserrat_14, MUTED, "");
    column(date_label, 107, 108);

    lv_obj_t *card = lv_obj_create(screen);
    lv_obj_remove_style_all(card);
    lv_obj_set_pos(card, 4, 127);
    lv_obj_set_size(card, 312, 109);
    lv_obj_set_style_radius(card, 12, 0);
    lv_obj_set_style_bg_color(card, lv_color_hex(CARD), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    row(DASH_CPU, "CPU", card);
    row(DASH_RAM, "RAM", card);
    row(DASH_GPU, "GPU", card);
    row(DASH_DISK, "Disk", card);

    lv_timer_create(crab_tick, BUDDY_MASCOT_FRAME_MS, NULL);
    dash_ui_show(NULL);
}
