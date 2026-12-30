/* Draws the real screens (firmware/src/dash_ui.c) for some lines, checks the layout and saves each picture.
 * sim.py builds and runs it. */
#include <stdio.h>
#include <string.h>
#include "lvgl.h"
#include "dash.h"

#define W 320
#define H 240

static lv_color_t frame[W * H];
static int failures;

static void check(bool ok, const char *what, const char *detail)
{
    if (ok) return;
    failures++;
    printf("FAIL %s: %s\n", what, detail);
}

static void flush(lv_disp_drv_t *drv, const lv_area_t *a, lv_color_t *px)
{
    for (int y = a->y1; y <= a->y2; y++, px += lv_area_get_width(a)) memcpy(&frame[y * W + a->x1], px, sizeof *px * lv_area_get_width(a));
    lv_disp_flush_ready(drv);
}

static void run(int ms)
{
    for (; ms > 0; ms -= 10) {
        lv_tick_inc(10);
        lv_timer_handler();
    }
}

static void save(const char *dir, const char *name)
{
    char path[512];
    snprintf(path, sizeof path, "%s/%s.ppm", dir, name);
    FILE *f = fopen(path, "wb");
    if (!f) { check(false, "cannot write", path); return; }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int i = 0; i < W * H; i++) {
        uint32_t c = lv_color_to32(frame[i]);
        fputc(c >> 16 & 255, f); fputc(c >> 8 & 255, f); fputc(c & 255, f);
    }
    fclose(f);
}

/* Each text must fit in its label and in the screen, and between two texts in a row there must be some space. */
static lv_obj_t *labels[64];
static int label_count;

static lv_area_t text_area(lv_obj_t *obj)
{
    lv_area_t a = obj->coords;
    lv_point_t size;
    if (lv_label_get_long_mode(obj) == LV_LABEL_LONG_DOT) return a; /* it wraps, and dots replace the rest */
    lv_txt_get_size(&size, lv_label_get_text(obj), lv_obj_get_style_text_font(obj, 0), 0, 0, LV_COORD_MAX, 0);
    a.x1 += (lv_area_get_width(&a) - size.x) / 2; /* fixed width: centred. Otherwise the box is the text. */
    a.x2 = a.x1 + size.x - 1;
    return a;
}

static void find_labels(lv_obj_t *obj)
{
    if (lv_obj_has_flag(obj, LV_OBJ_FLAG_HIDDEN)) return;
    if (lv_obj_check_type(obj, &lv_label_class) && *lv_label_get_text(obj) && label_count < 64) labels[label_count++] = obj;
    for (uint32_t i = 0; i < lv_obj_get_child_cnt(obj); i++) find_labels(lv_obj_get_child(obj, i));
}

static void check_layout(const char *scene)
{
    label_count = 0;
    find_labels(lv_scr_act());
    for (int i = 0; i < label_count; i++) {
        lv_area_t a = text_area(labels[i]), both;
        char detail[128];
        snprintf(detail, sizeof detail, "%s, \"%s\"", scene, lv_label_get_text(labels[i]));
        check(a.x1 >= DASH_BAR && a.y1 >= 0 && a.x2 < W && a.y2 < H, "text on the bar or outside the screen", detail);
        check(lv_area_get_width(&a) <= lv_obj_get_width(labels[i]), "text cut", detail);
        lv_area_increase(&a, 5, 0);
        for (int j = i + 1; j < label_count; j++) {
            lv_area_t b = text_area(labels[j]);
            check(!_lv_area_intersect(&both, &a, &b), "too near to another text", detail);
        }
    }
}

/* The bar has an icon for each page. Only the icon of the page on the screen is bright. page -1: no icon is bright.
 * The first 32 rows of an icon's third are for its red circle. */
static void check_bar(const char *scene, int page)
{
    for (int i = 0; i < DASH_PAGES; i++) {
        int light = 0;
        for (int y = i * H / DASH_PAGES + 32; y < (i + 1) * H / DASH_PAGES; y++)
            for (int x = 0; x < DASH_BAR; x++) light = LV_MAX(light, (int)(lv_color_to32(frame[y * W + x]) >> 8 & 255));
        check(i == page ? light > 0xD8 : light > 0x60 && light < 0xC0, "wrong light on an icon", scene);
    }
}

/* The red circle on an icon shows its text and stays in the bar, above the middle of the icon. No text: no circle. */
static void check_badges(const char *scene, const char *first, const char *second, const char *third)
{
    const char *want[DASH_PAGES] = {first, second, third};
    int next = 0;
    label_count = 0;
    find_labels(lv_layer_top());
    for (int i = 0; i < DASH_PAGES; i++) {
        int top = i * H / DASH_PAGES, red = 0;
        for (int y = top; y < top + H / DASH_PAGES; y++)
            for (int x = 0; x < DASH_BAR; x++) {
                uint32_t c = lv_color_to32(frame[y * W + x]);
                red += (c >> 16 & 255) > 0xC8 && (c >> 8 & 255) < 0x60;
            }
        check(*want[i] ? red > 100 : !red, "red circle", scene);
        if (!*want[i]) continue;
        if (next == label_count || strcmp(lv_label_get_text(labels[next]), want[i])) {
            check(false, "wrong number on an icon", scene);
            continue;
        }
        lv_obj_t *circle = labels[next++];
        lv_area_t a = circle->coords;
        lv_point_t size;
        lv_txt_get_size(&size, want[i], lv_obj_get_style_text_font(circle, 0), 0, 0, LV_COORD_MAX, 0);
        check(a.x1 >= 0 && a.x2 < DASH_BAR && a.y1 >= top && a.y2 < top + 32, "circle at a wrong place", scene);
        check(size.x <= lv_obj_get_content_width(circle), "number cut", scene);
    }
    check(next == label_count, "a number too many on the icons", scene);
}

static dash_model_t model;
static dash_list_t list;
static dash_badges_t badges;

static void show_badges(const char *line)
{
    check(dash_parse_badges(line, &badges), "good line refused", line);
    dash_ui_show_badges(&badges);
    run(100);
}

static void scene(const char *dir, const char *name, const char *line)
{
    if (dash_parse(line, &model)) dash_ui_show(&model);
    else if (dash_parse_list(line, &list)) dash_ui_show_list(&list);
    else check(false, "good line refused", name);
    run(1500);
    check_layout(name);
    check_bar(name, line[1] == 'D' ? 0 : line[4] - '0');
    check_badges(name, "", "3", "12");
    save(dir, name);
}

int main(int argc, char **argv)
{
    static const struct { const char *name, *line; } scenes[] = {
        {"working", "CD2|15:42|Sun 27 Dec|Claude|18|1|resets~Fri 21:00|Week|26|0|ends in~5 d 5 h|CPU|48|2|3.9 GHz|RAM|82|2|2.8 GB free|GPU|12|2|3D|Disk|3|2|37 GB free|CPU|7|2||RAM|31|2|11 GB free|END"},
        {"two_limits", "CD2|08:05|Mon 4 Jan|5-hour|7|1|resets~4 h 51 min|Weekly|0|1|resets~Mon 11:00|CPU|4|2|0.9 GHz|RAM|61|2|6.1 GB free|GPU|0|2||Disk|0|2|37 GB free|CPU|-1|2|not set up|RAM|-1|2||END"},
        {"alert", "CD2|23:59|Wed 30 Sep|5-hour|100|4|resets~4 h 59 min|Weekly|96|4|resets~Wed 23:59|CPU|100|4|4.4 GHz|RAM|97|4|0.4 GB free|GPU|88|3|Compute|Disk|100|4|888 GB free|CPU|100|4||RAM|96|4|0.6 GB free|END"},
        {"old_numbers", "CD2|20:20|Sat 26 Dec|Claude|88|0|resets~Wed 20:00|Week|100|0|ends in~23 h 59 min|CPU|100|4|4.4 GHz|RAM|100|4|0.1 GB free|GPU|100|4|Video|Disk|100|4|1.2 TB free|CPU|-1|2|no answer|RAM|-1|2||END"},
        {"no_claude", "CD2|11:11|Fri 1 Jan|Claude|-1|0|~no data yet|Week|-1|0|~no data yet|CPU|21|2|2.0 GHz|RAM|70|2|4.7 GB free|GPU|-1|2||Disk|-1|2||CPU|2|2||RAM|88|3|1.9 GB free|END"},
        {"sessions", "CL2|1|Herdr: 3 for you|15:42||3|LOGIN PAGE|answer~2 min|4|import script|error~3 h|2|Weekly report for the whole team|done~14 min|END"},
        {"tasks", "CL2|2|Paperclip: 12 open|1/3   15:42||4|Update the price list for the spring sale and send it to the printer before Friday|blocked~3 d|3|Read the draft of the manual|review~5 h|2|Move the old photos to the new disk and check that each one opens|doing~now|0|Order paper|to do~23 h|0|Ideas for the garden|backlog~120 d|END"},
        {"widest", "CL2|2|WWWWWWWWWWWWWW|99/99   23:59||4|WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW|blocked~59 min|3|iiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiii|answer~59 min|2|Donaudampfschifffahrtsgesellschaftskapitaensmuetze|backlog~999 d|END"},
        {"nobody", "CL2|1|Herdr|15:42|No session needs you.|END"},
        {"no_key", "CL2|2|Paperclip|15:42|No key yet.~Run: python crabdash.py paperclip|END"},
        {"back", "CD2|15:43|Sun 27 Dec|Claude|18|1|resets~Fri 21:00|Week|26|0|ends in~5 d 5 h|CPU|48|2|3.9 GHz|RAM|82|2|2.8 GB free|GPU|12|2|3D|Disk|3|2|37 GB free|CPU|7|2||RAM|31|2|11 GB free|END"},
    };
#define METER "a|1|1|b|"
#define METERS7 METER METER METER METER METER METER METER
    static const char *bad[] = {
        "", "END", "CRABDASH 2",
        "CD1|15:42|Sun 27 Dec|" METERS7 METER "END",
        "CD2|15:42|Sun 27 Dec|" METERS7 "END",
        "CD2|15:42|Sun 27 Dec|" METERS7 "a|1|1|END",
        "CD2|15:42|Sun 27 Dec|" METERS7 "a|1|1|b",
        "CD2|15:42|Sun 27 Dec|" METERS7 METER "END|END",
        "CD2|15:42|Sun 27 Dec|" METERS7 METER METER "END",
        "|15:42|Sun 27 Dec|" METERS7 METER "END",
        "CL1|1|a|b|c|END", "CL2|1|a|b|END", "CL2|1|a|b|c", "CL2|1|a|b|c|END|", "CL2|1|a|b|c|1|text|END",
        "CB1||3|12|END", "CB2||3|END", "CB2||3|12|1|END", "CB2||3|12", "CB2||3|12|END|", "|||12|END",
        "CL2|1|a|b|c|1|text|note|2|END", "CL2|1|a|b|c|1|t|n|1|t|n|1|t|n|1|t|n|1|t|n|1|t|n|END",
    };
    const char *dir = argc > 1 ? argv[1] : ".";
    static lv_color_t buf[W * 24]; /* the same strip size as the display */
    static lv_disp_draw_buf_t draw_buf;
    static lv_disp_drv_t drv;
    lv_init();
    lv_disp_draw_buf_init(&draw_buf, buf, NULL, W * 24);
    lv_disp_drv_init(&drv);
    drv.hor_res = W;
    drv.ver_res = H;
    drv.flush_cb = flush;
    drv.draw_buf = &draw_buf;
    lv_disp_drv_register(&drv);

    dash_ui_init();
    run(1000);
    check_layout("waiting");
    check_bar("waiting", -1);
    char waiting_text[64];
    snprintf(waiting_text, sizeof waiting_text, "%s", label_count ? lv_label_get_text(labels[0]) : "");
    save(dir, "waiting");
    check_badges("waiting", "", "", "");

    show_badges("CB2||3|12|END"); /* on all pictures, also on those of the board check */
    if (argc > 2) scene(dir, "line", argv[2]); /* for example from crabdash.py once */
    for (size_t i = 0; i < sizeof scenes / sizeof *scenes; i++) scene(dir, scenes[i].name, scenes[i].line);
    scene(dir, "tasks", scenes[6].line);
    dash_ui_show(NULL); /* the PC goes away while a list shows */
    run(1500);
    check_layout("away");
    check_bar("away", -1);
    save(dir, "away");
    check(label_count > 0 && !strcmp(lv_label_get_text(labels[0]), waiting_text), "not the dashboard", "away");
    check_badges("away", "", "", "");
    show_badges("CB2|1|99+|88|END");
    check_badges("wide numbers", "1", "99+", "88");
    save(dir, "wide_numbers");
    show_badges("CB2||7||END");
    check_badges("one number", "", "7", "");
    dash_model_t before = model;
    dash_list_t list_before = list;
    dash_badges_t badges_before = badges;
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++)
        check(!dash_parse(bad[i], &model) && !dash_parse_list(bad[i], &list) && !dash_parse_badges(bad[i], &badges), "bad line accepted", bad[i]);
    char longline[DASH_LINE_MAX + 2];
    memset(longline, '|', sizeof longline);
    longline[sizeof longline - 1] = 0;
    check(!dash_parse(longline, &model) && !dash_parse_list(longline, &list) && !dash_parse_badges(longline, &badges), "bad line accepted", "too long");
    check(!memcmp(&before, &model, sizeof model) && !memcmp(&list_before, &list, sizeof list) && !memcmp(&badges_before, &badges, sizeof badges),
          "a bad line changed the model", "");
    dash_parse_badges("CB2|12345|123|1234567890|END", &badges);
    check(!strcmp(badges.text[0], "123") && !strcmp(badges.text[1], "123") && !strcmp(badges.text[2], "123"), "limits", "long numbers");
    check(dash_parse("CD2|15:42|Sun 27 Dec|" METERS7 METER "END", &model), "good line refused", "8 meters");
    dash_parse_list("CL2|7|1234567890123456789012345|12345678901234567|m|77|t|123456789012345678901234567890|END", &list);
    check(list.page == DASH_PAGES - 1 && list.rows == 1 && strlen(list.title) == 23 && strlen(list.corner) == 15 && list.row[0].color == DASH_COLORS - 1 &&
          strlen(list.row[0].note) == 23, "limits", "long or wild list fields");
    dash_parse("CD2|123456789|1234567890123456789|12345678901|999|77|123456789012345678901234567890|c|-7|-1|d|e|x|2|f|g|4|2|h|i|5|2|j|k|6|2|l|m|7|2|n|o|8|2|p|END", &model);
    check(!strcmp(model.clock, "1234567") && !strcmp(model.meter[7].text, "p") && !strcmp(model.meter[0].name, "1234567") &&
          model.meter[0].pct == 100 && model.meter[0].color == DASH_COLORS - 1 && strlen(model.meter[0].text) == 23 &&
          model.meter[1].pct == -1 && model.meter[1].color == 0 && model.meter[2].pct == 0, "limits", "long or wild fields");
    puts(failures ? "FAILED" : "PASS");
    return failures != 0;
}
