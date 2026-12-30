/* The CrabDash screens. On the left of each one: a bar with an icon for each page. An icon can have a red circle with a
 * number.
 * The dashboard: two rings for Claude, the clock between them, four rows for the PC and two for the server.
 * The list: a title and up to five rows.
 * The colours come from ClawPal by MinimalPulse (GPL-3.0). */
#include "dash.h"
#include <stdlib.h>
#include <string.h>
#include "lvgl.h"
#include "icons.h"

/* ClawPal's "crab" theme (themes/themes.json) and its Claude colour. The blue keeps the PC apart from Claude. */
#define BG 0x101010
#define CARD 0x191919
#define TEXT 0xF5F1EB
#define MUTED 0xB1A9A0
#define BUTTON 0x343230 /* behind the bright icon */
#define DARK_ICON 0x8A837B
static const uint32_t colors[DASH_COLORS] = {
    [DASH_GREY] = MUTED, [DASH_CLAUDE] = 0xDE7656, [DASH_PC] = 0x4A9BC8, [DASH_WARNING] = 0xFBB315, [DASH_CRITICAL] = 0xE5484D,
};

#define LEFT (DASH_BAR + 4) /* the cards */
#define WIDTH (316 - LEFT)
#define RING 84
#define COLUMN 92    /* width of the texts in the top half */
#define ROW_TEXT 180 /* width of the text in a row of the list */

static const dash_model_t waiting = {
    .clock = "--:--",
    .date = "Waiting\nfor PC",
    .meter = {{"Claude", -1, DASH_GREY, ""}, {"Week", -1, DASH_GREY, ""}, {"CPU", -1, DASH_PC, ""},
              {"RAM", -1, DASH_PC, ""}, {"GPU", -1, DASH_PC, ""}, {"Disk", -1, DASH_PC, ""},
              {"CPU", -1, DASH_PC, ""}, {"RAM", -1, DASH_PC, ""}},
};

static struct { lv_obj_t *name, *meter, *pct, *text; } ui[DASH_METERS];
static struct { lv_obj_t *card, *mark, *text, *note; } list_row[DASH_ROWS];
static struct { lv_obj_t *button, *icon, *badge; } page_icon[DASH_PAGES];
static lv_obj_t *dashboard, *clock_label, *date_label;
static lv_obj_t *list_screen, *list_title, *list_corner, *list_message;

#define COPY(to, from) lv_snprintf(to, sizeof to, "%s", from)

/* The number of fields, or 0 for a line that is too long, has more than max fields or has no END. */
static int split(const char *line, char buf[DASH_LINE_MAX + 1], char **field, int max)
{
    int n = 0;
    if (strlen(line) > DASH_LINE_MAX) return 0;
    char *p = strcpy(buf, line);
    while (p && n < max) {
        field[n++] = p;
        p = strchr(p, '|');
        if (p) *p++ = 0;
    }
    return p || strcmp(field[n - 1], "END") ? 0 : n;
}

static void break_line(char *text)
{
    if ((text = strchr(text, '~'))) *text = '\n';
}

bool dash_parse(const char *line, dash_model_t *out)
{
    enum { HEAD = 3, FIELDS = HEAD + 4 * DASH_METERS + 1 };
    char buf[DASH_LINE_MAX + 1], *field[FIELDS];
    if (split(line, buf, field, FIELDS) != FIELDS || strcmp(field[0], "CD2")) return false;
    COPY(out->clock, field[1]);
    COPY(out->date, field[2]);
    for (int i = 0; i < DASH_METERS; i++) {
        dash_meter_t *m = &out->meter[i];
        char **f = &field[HEAD + 4 * i];
        COPY(m->name, f[0]);
        m->pct = LV_CLAMP(-1, atoi(f[1]), 100);
        m->color = LV_CLAMP(0, atoi(f[2]), DASH_COLORS - 1);
        COPY(m->text, f[3]);
        break_line(m->text);
    }
    return true;
}

bool dash_parse_list(const char *line, dash_list_t *out)
{
    enum { HEAD = 5 };
    char buf[DASH_LINE_MAX + 1], *field[HEAD + 3 * DASH_ROWS + 1];
    int n = split(line, buf, field, HEAD + 3 * DASH_ROWS + 1) - HEAD - 1;
    if (n < 0 || n % 3 || strcmp(field[0], "CL2")) return false;
    out->page = LV_CLAMP(0, atoi(field[1]), DASH_PAGES - 1);
    COPY(out->title, field[2]);
    COPY(out->corner, field[3]);
    COPY(out->message, field[4]);
    break_line(out->message);
    out->rows = n / 3;
    for (int i = 0; i < out->rows; i++) {
        dash_row_t *r = &out->row[i];
        char **f = &field[HEAD + 3 * i];
        r->color = LV_CLAMP(0, atoi(f[0]), DASH_COLORS - 1);
        COPY(r->text, f[1]);
        COPY(r->note, f[2]);
        break_line(r->note);
    }
    return true;
}

bool dash_parse_badges(const char *line, dash_badges_t *out)
{
    enum { FIELDS = 1 + DASH_PAGES + 1 };
    char buf[DASH_LINE_MAX + 1], *field[FIELDS];
    if (split(line, buf, field, FIELDS) != FIELDS || strcmp(field[0], "CB2")) return false;
    for (int i = 0; i < DASH_PAGES; i++) COPY(out->text[i], field[1 + i]);
    return true;
}

static lv_obj_t *label(lv_obj_t *parent, const lv_font_t *font, uint32_t color)
{
    lv_obj_t *obj = lv_label_create(parent);
    lv_obj_set_style_text_font(obj, font, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    return obj;
}

static lv_obj_t *box(lv_obj_t *parent, lv_coord_t x, lv_coord_t y, lv_coord_t w, lv_coord_t h, lv_coord_t radius)
{
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, h);
    lv_obj_set_style_radius(obj, radius, 0);
    lv_obj_set_style_bg_color(obj, lv_color_hex(CARD), 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    return obj;
}

static void empty_screen(lv_obj_t *screen)
{
    lv_obj_set_style_bg_color(screen, lv_color_hex(BG), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    lv_obj_clear_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
}

/* x: from the middle of the parent */
static lv_obj_t *icon(lv_obj_t *parent, const lv_img_dsc_t *picture, lv_coord_t x)
{
    lv_obj_t *obj = lv_img_create(parent);
    lv_img_set_src(obj, picture);
    lv_obj_set_style_img_recolor(obj, lv_color_hex(DARK_ICON), 0);
    lv_obj_set_style_img_recolor_opa(obj, LV_OPA_COVER, 0);
    lv_obj_align(obj, LV_ALIGN_CENTER, x, 0);
    return obj;
}

/* A red circle at the top right of an icon. Two or three characters make it wider, to the left. */
static lv_obj_t *badge(lv_obj_t *bar, lv_coord_t y)
{
    lv_obj_t *obj = label(bar, &lv_font_montserrat_14, 0xFFFFFF);
    lv_obj_set_style_bg_color(obj, lv_color_hex(colors[DASH_CRITICAL]), 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(obj, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_pad_hor(obj, 4, 0);
    lv_obj_set_style_pad_ver(obj, 1, 0);
    lv_obj_set_style_min_width(obj, lv_font_get_line_height(&lv_font_montserrat_14) + 2, 0);
    lv_obj_set_style_text_align(obj, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(obj, LV_ALIGN_TOP_RIGHT, -1, y);
    return obj;
}

/* The PC program gives each icon a third of the height, and some dots on the right of the bar (page_after). */
static void bar_init(void)
{
    static const lv_img_dsc_t *const pictures[DASH_PAGES] = {&icon_dashboard, &icon_herdr, &icon_paperclip};
    lv_obj_t *bar = box(lv_layer_top(), 0, 0, DASH_BAR, 240, 0); /* this layer is above both screens */
    for (int i = 0; i < DASH_PAGES; i++) {
        page_icon[i].button = box(bar, 2, 80 * i + 20, DASH_BAR - 4, 40, 8);
        lv_obj_set_style_bg_color(page_icon[i].button, lv_color_hex(BUTTON), 0);
        page_icon[i].icon = icon(page_icon[i].button, pictures[i], 0);
        page_icon[i].badge = badge(bar, 80 * i + 12);
    }
}

/* page: the one on the screen, -1 = none */
static void light_icon(int page)
{
    for (int i = 0; i < DASH_PAGES; i++) {
        lv_obj_set_style_bg_opa(page_icon[i].button, i == page ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
        lv_obj_set_style_img_recolor(page_icon[i].icon, lv_color_hex(i == page ? TEXT : DARK_ICON), 0);
    }
}

void dash_ui_show_badges(const dash_badges_t *badges)
{
    for (int i = 0; i < DASH_PAGES; i++) {
        lv_label_set_text(page_icon[i].badge, badges->text[i]);
        if (*badges->text[i]) lv_obj_clear_flag(page_icon[i].badge, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(page_icon[i].badge, LV_OBJ_FLAG_HIDDEN);
    }
}

/* The top half has three columns. */
static void column(lv_obj_t *text, lv_coord_t x, lv_coord_t y)
{
    lv_obj_set_pos(text, x, y);
    lv_obj_set_width(text, COLUMN);
    lv_obj_set_style_text_align(text, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(text, LV_LABEL_LONG_CLIP);
}

static void ring(int i, lv_coord_t x)
{
    lv_obj_t *arc = ui[i].meter = lv_arc_create(dashboard);
    lv_obj_remove_style(arc, NULL, LV_PART_KNOB);
    lv_obj_clear_flag(arc, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(arc, x, 3);
    lv_obj_set_size(arc, RING, RING);
    lv_arc_set_rotation(arc, 135);
    lv_arc_set_bg_angles(arc, 0, 270);
    lv_obj_set_style_arc_width(arc, 8, 0);
    lv_obj_set_style_arc_width(arc, 8, LV_PART_INDICATOR);
    lv_obj_set_style_arc_opa(arc, LV_OPA_30, 0);
    ui[i].pct = label(arc, &lv_font_montserrat_20, TEXT);
    lv_obj_align(ui[i].pct, LV_ALIGN_CENTER, 0, -7);
    ui[i].name = label(arc, &lv_font_montserrat_14, MUTED);
    lv_obj_align(ui[i].name, LV_ALIGN_CENTER, 0, 12);
    ui[i].text = label(dashboard, &lv_font_montserrat_14, TEXT); /* the first line is in the gap of the ring */
    column(ui[i].text, x + (RING - COLUMN) / 2, 75);
}

/* A card for one computer: its icon, and the rows of its meters. */
static void computer(int first, int rows, const lv_img_dsc_t *picture, lv_coord_t y)
{
    lv_obj_t *card = box(dashboard, LEFT, y, WIDTH, 20 * rows + 3, 10);
    icon(card, picture, 18 - WIDTH / 2);
    for (int i = first; i < first + rows; i++) {
        y = 20 * (i - first) - 10 * (rows - 1); /* from the middle of the card */
        ui[i].name = label(card, &lv_font_montserrat_14, TEXT);
        lv_obj_align(ui[i].name, LV_ALIGN_LEFT_MID, 36, y);
        lv_obj_t *obj = ui[i].meter = lv_bar_create(card);
        lv_obj_set_size(obj, 50, 7);
        lv_obj_align(obj, LV_ALIGN_LEFT_MID, 72, y);
        lv_obj_set_style_radius(obj, 4, 0);
        lv_obj_set_style_radius(obj, 4, LV_PART_INDICATOR);
        lv_obj_set_style_bg_opa(obj, LV_OPA_30, 0);
        lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, LV_PART_INDICATOR);
        ui[i].pct = label(card, &lv_font_montserrat_16, TEXT);
        lv_obj_align(ui[i].pct, LV_ALIGN_RIGHT_MID, 168 - WIDTH, y);
        ui[i].text = label(card, &lv_font_montserrat_14, MUTED);
        lv_obj_align(ui[i].text, LV_ALIGN_RIGHT_MID, -8, y);
    }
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
    static const dash_badges_t no_badges;
    light_icon(model ? 0 : -1);
    if (!model) {
        model = &waiting;
        dash_ui_show_badges(&no_badges);
    }
    lv_label_set_text(clock_label, model->clock);
    lv_label_set_text(date_label, model->date);
    for (int i = 0; i < DASH_METERS; i++) show_meter(i, &model->meter[i]);
    if (lv_scr_act() != dashboard) lv_scr_load(dashboard);
}

static void show_row(int i, const dash_row_t *r)
{
    lv_obj_t *text = list_row[i].text;
    lv_color_t color = lv_color_hex(colors[r->color]);
    const lv_font_t *font = &lv_font_montserrat_16;
    lv_point_t size;
    lv_txt_get_size(&size, r->text, font, 0, 0, LV_COORD_MAX, 0);
    if (size.x > ROW_TEXT) font = &lv_font_montserrat_14; /* a long text: smaller, in two lines */
    lv_txt_get_size(&size, r->text, font, 0, 0, ROW_TEXT, 0);
    lv_obj_set_style_text_font(text, font, 0);
    lv_obj_set_height(text, LV_MIN(size.y, 2 * lv_font_get_line_height(font)));
    lv_label_set_text(text, r->text);
    lv_label_set_text(list_row[i].note, r->note);
    lv_obj_set_style_text_color(list_row[i].note, color, 0);
    lv_obj_set_style_bg_color(list_row[i].mark, color, 0);
}

void dash_ui_show_list(const dash_list_t *list)
{
    light_icon(list->page);
    lv_label_set_text(list_title, list->title);
    lv_label_set_text(list_corner, list->corner);
    lv_label_set_text(list_message, list->rows ? "" : list->message);
    for (int i = 0; i < DASH_ROWS; i++) {
        if (i < list->rows) {
            show_row(i, &list->row[i]);
            lv_obj_clear_flag(list_row[i].card, LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(list_row[i].card, LV_OBJ_FLAG_HIDDEN);
        }
    }
    if (lv_scr_act() != list_screen) lv_scr_load(list_screen);
}

static void list_init(void)
{
    list_screen = lv_obj_create(NULL);
    empty_screen(list_screen);
    list_title = label(list_screen, &lv_font_montserrat_16, TEXT);
    lv_label_set_long_mode(list_title, LV_LABEL_LONG_DOT);
    lv_obj_set_size(list_title, 164, lv_font_get_line_height(&lv_font_montserrat_16));
    lv_obj_align(list_title, LV_ALIGN_TOP_LEFT, LEFT + 6, 9);
    list_corner = label(list_screen, &lv_font_montserrat_14, MUTED);
    lv_obj_align(list_corner, LV_ALIGN_TOP_RIGHT, -10, 10);
    list_message = label(list_screen, &lv_font_montserrat_14, MUTED);
    lv_obj_set_style_text_align(list_message, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(list_message, LV_ALIGN_CENTER, DASH_BAR / 2, 0);
    for (int i = 0; i < DASH_ROWS; i++) {
        lv_obj_t *card = list_row[i].card = box(list_screen, LEFT, 35 + 41 * i, WIDTH, 38, 8);
        list_row[i].mark = box(card, 8, 7, 4, 24, 2);
        list_row[i].text = label(card, &lv_font_montserrat_16, TEXT);
        lv_label_set_long_mode(list_row[i].text, LV_LABEL_LONG_DOT);
        lv_obj_set_width(list_row[i].text, ROW_TEXT);
        lv_obj_align(list_row[i].text, LV_ALIGN_LEFT_MID, 20, 0);
        list_row[i].note = label(card, &lv_font_montserrat_14, MUTED);
        lv_obj_set_style_text_align(list_row[i].note, LV_TEXT_ALIGN_RIGHT, 0);
        lv_obj_align(list_row[i].note, LV_ALIGN_RIGHT_MID, -8, 0);
    }
}

void dash_ui_init(void)
{
    dashboard = lv_scr_act();
    empty_screen(dashboard);
    ring(0, LEFT);
    ring(1, LEFT + WIDTH - RING);
    clock_label = label(dashboard, &lv_font_montserrat_28, TEXT);
    column(clock_label, LEFT + (WIDTH - COLUMN) / 2, 23);
    date_label = label(dashboard, &lv_font_montserrat_14, MUTED);
    column(date_label, LEFT + (WIDTH - COLUMN) / 2, 55);
    computer(DASH_RINGS, 4, &icon_pc, 108);
    computer(DASH_RINGS + 4, 2, &icon_server, 194);
    list_init();
    bar_init();
    dash_ui_show(NULL);
}
