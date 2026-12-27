// CrabDash on the "Cheap Yellow Display": screen, touch and USB serial. The picture is in dash_ui.c.
#include <Arduino.h>
#include <Preferences.h>
// LovyanGFX reads the display chip and selects the board: 2432S028R with ILI9341 or ST7789, or Guition's 2432W328C.
#define LGFX_ESP32_2432S028
#define LGFX_ESP32_2432W328
#include <LovyanGFX.hpp>
#include <LGFX_AUTODETECT.hpp>
#include <lvgl.h>
#include "dash.h"

static const int W = 320, H = 240;
static const uint32_t AWAY_MS = 10 * 1000, OFF_MS = 5 * 60 * 1000; // time without a good line
static const uint8_t LIGHT[] = {255, 128, 38};                     // 100 %, 50 %, 15 %
static const uint8_t LIGHT_AWAY = 26;
static const uint32_t TAP_MS = 40, HOLD_MS = 1500;

static LGFX lcd;
static Preferences saved;
static uint8_t light;
static bool flipped;
static uint32_t last_line; // time of the last good line
static bool away = true;

static void flush(lv_disp_drv_t *drv, const lv_area_t *a, lv_color_t *px)
{
    lcd.pushImage(a->x1, a->y1, lv_area_get_width(a), lv_area_get_height(a), (lgfx::rgb565_t *)px);
    lv_disp_flush_ready(drv);
}

static void hello() { Serial.println("CRABDASH 1"); }

static void read_serial()
{
    static char line[DASH_LINE_MAX + 2];
    static size_t length;
    static dash_model_t model;
    while (Serial.available()) {
        char c = Serial.read();
        if (c != '\n') {
            if (c != '\r' && length < sizeof line - 1) line[length++] = c; // a longer line is refused below
            continue;
        }
        line[length] = 0;
        length = 0;
        if (!strcmp(line, "?")) hello();
        else if (dash_parse(line, &model)) {
            last_line = millis();
            away = false;
            dash_ui_show(&model);
        }
    }
}

static void check_away()
{
    static int shown = -1;
    uint32_t quiet = millis() - last_line;
    if (quiet >= AWAY_MS && !away) {
        away = true;
        dash_ui_show(NULL);
    }
    int level = quiet < AWAY_MS ? LIGHT[light] : quiet < OFF_MS ? LIGHT_AWAY : 0;
    if (level != shown) lcd.setBrightness(shown = level);
}

// A tap: the next brightness. A long touch: the picture upside down, for the other way to put the board on the desk.
static void check_touch()
{
    static uint32_t next, start;
    static bool down, held;
    uint32_t now = millis();
    if ((int32_t)(now - next) < 0) return;
    next = now + 20;
    bool touched = !away && lcd.getTouch((int16_t *)nullptr, (int16_t *)nullptr);
    if (touched && !down) {
        start = now;
        held = false;
    } else if (touched && !held && now - start >= HOLD_MS) {
        held = true;
        flipped = !flipped;
        saved.putBool("flipped", flipped);
        lcd.setRotation(flipped ? 3 : 1);
        lv_obj_invalidate(lv_scr_act());
    } else if (!touched && down && !held && !away && now - start >= TAP_MS) {
        light = (light + 1) % sizeof LIGHT;
        saved.putUChar("light", light);
    }
    down = touched;
}

void setup()
{
    static lv_color_t buffer[W * 24];
    static lv_disp_draw_buf_t draw_buffer;
    static lv_disp_drv_t driver;

    for (int led : {4, 16, 17}) { // the RGB LED on the back: high = off
        pinMode(led, OUTPUT);
        digitalWrite(led, HIGH);
    }
    Serial.setRxBufferSize(1024);
    Serial.begin(115200);
    saved.begin("crabdash");
    light = saved.getUChar("light", 0) % sizeof LIGHT;
    flipped = saved.getBool("flipped", false);

    bool found = lcd.init();
    lcd.setRotation(flipped ? 3 : 1);
    lcd.fillScreen(TFT_BLACK);
    Serial.printf("\ndisplay %s, board %d, %dx%d\n", found ? "found" : "NOT found", (int)lcd.getBoard(), (int)lcd.width(), (int)lcd.height());

    lv_init();
    lv_disp_draw_buf_init(&draw_buffer, buffer, NULL, W * 24);
    lv_disp_drv_init(&driver);
    driver.hor_res = W;
    driver.ver_res = H;
    driver.flush_cb = flush;
    driver.draw_buf = &draw_buffer;
    lv_disp_drv_register(&driver);
    dash_ui_init();
    last_line = millis();
    hello();
}

void loop()
{
    read_serial();
    check_away();
    check_touch();
    lv_timer_handler();
    delay(5);
}
