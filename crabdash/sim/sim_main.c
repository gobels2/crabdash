/* Draws the real screen (firmware/src/dash_ui.c) for some lines, checks the layout and saves each picture.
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

/* Each text must fit in its label and in the screen, and no two texts may touch. */
static lv_obj_t *labels[64];
static int label_count;

static lv_area_t text_area(lv_obj_t *obj)
{
    lv_area_t a = obj->coords;
    lv_point_t size;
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
        check(a.x1 >= 0 && a.y1 >= 0 && a.x2 < W && a.y2 < H, "text outside the screen", detail);
        check(lv_area_get_width(&a) <= lv_obj_get_width(labels[i]), "text cut", detail);
        for (int j = i + 1; j < label_count; j++) {
            lv_area_t b = text_area(labels[j]);
            check(!_lv_area_intersect(&both, &a, &b), "texts touch", detail);
        }
    }
}

int main(int argc, char **argv)
{
    static const struct { const char *name, *line; } scenes[] = {
        {"working", "CD1|15:42|Sun 27 Dec|1|36|2 h 14 min|51|Thu 09:00|48|3.9 GHz|82|2.8 GB free|12|3D|3|37 GB free|END"},
        {"idle", "CD1|08:05|Mon 4 Jan|0|7|4 h 51 min|0|Mon 11:00|4|0.9 GHz|61|6.1 GB free|0||0|37 GB free|END"},
        {"alert", "CD1|23:59|Wed 30 Sep|2|100|4 h 59 min|96|23 h 59 min|100|4.4 GHz|97|0.4 GB free|88|Video|100|1.2 TB free|END"},
        {"no_news", "CD1|20:20|Sat 26 Dec|3|62|now|88|Wed 20:00|100|4.4 GHz|100|0.1 GB free|100|Compute|100|1.2 TB free|END"},
        {"no_claude", "CD1|11:11|Fri 1 Jan|3|-1|no data yet|-1|no data yet|21|2.0 GHz|70|4.7 GB free|-1||-1||END"},
    };
    static const char *bad[] = {
        "", "END", "CRABDASH 1",
        "CD2|15:42|Sun 27 Dec|1|36|a|51|b|48|c|82|d|12|e|3|f|END",
        "CD1|15:42|Sun 27 Dec|1|36|a|51|b|48|c|82|d|12|e|3|END",
        "CD1|15:42|Sun 27 Dec|1|36|a|51|b|48|c|82|d|12|e|3|f",
        "CD1|15:42|Sun 27 Dec|1|36|a|51|b|48|c|82|d|12|e|3|f|END|END",
        "|15:42|Sun 27 Dec|1|36|a|51|b|48|c|82|d|12|e|3|f|END",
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
    save(dir, "waiting");

    static dash_model_t model;
    if (argc > 2) { /* one line from the command line, for example from crabdash.py once */
        check(dash_parse(argv[2], &model), "bad line", argv[2]);
        dash_ui_show(&model);
        run(1500);
        check_layout("line");
        save(dir, "line");
    }
    for (size_t i = 0; i < sizeof scenes / sizeof *scenes; i++) {
        check(dash_parse(scenes[i].line, &model), "good line refused", scenes[i].name);
        dash_ui_show(&model);
        run(1500);
        check_layout(scenes[i].name);
        save(dir, scenes[i].name);
    }
    dash_model_t before = model;
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) check(!dash_parse(bad[i], &model), "bad line accepted", bad[i]);
    char longline[DASH_LINE_MAX + 2];
    memset(longline, '|', sizeof longline);
    longline[sizeof longline - 1] = 0;
    check(!dash_parse(longline, &model), "bad line accepted", "too long");
    check(!memcmp(&before, &model, sizeof model), "a bad line changed the model", "");
    dash_parse("CD1|123456789|1234567890123456789|9|999|123456789012345678901234567890|-7|x|a|b|82|d|12|e|3|f|END", &model);
    check(!strcmp(model.clock, "1234567") && model.mood == DASH_MOODS - 1 && model.meter[0].pct == 100 && model.meter[1].pct == -1 &&
          strlen(model.meter[0].text) == 23 && model.meter[2].pct == 0, "limits", "long or wild fields");
    puts(failures ? "FAILED" : "PASS");
    return failures != 0;
}
