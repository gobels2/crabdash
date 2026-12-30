// CrabDash on the "Cheap Yellow Display": screen, touch and USB serial. The picture is in dash_ui.c.
#include <Arduino.h>
#include <Preferences.h>
// LovyanGFX reads the ID of the display chip and selects its settings for this board: ILI9341 or ST7789.
#define LGFX_ESP32_2432S028
#include <LovyanGFX.hpp>
#include <LGFX_AUTODETECT.hpp>
#include <lvgl.h>
#include "dash.h"

static const int W = 320, H = 240;
static const uint32_t AWAY_MS = 10 * 1000, OFF_MS = 5 * 60 * 1000; // time without a good line
static const uint8_t LIGHT[] = {255, 128, 38};                     // 100 %, 50 %, 15 %
static const uint8_t LIGHT_AWAY = 26;
static const uint32_t TAP_MS = 40, GAP_MS = 60, HOLD_MS = 1500, TURN_MS = 6000;

// The board with two USB connectors has an ST7789 that LovyanGFX does not know: its ID is 81 B3, or it tells no ID
// (forum.arduino.cc/t/1407350, post 10). Do not define LGFX_ESP32_2432W328: that board has the same ID and other pins.
// The start is that of the board's factory demo: the chip's own defaults, no inversion, RGB order.
struct PanelST7789 : lgfx::Panel_ST7789 {
    bool init(bool use_reset) override
    {
        if (!Panel_Device::init(use_reset)) return false;
        send(CMD_SWRESET, 150);
        send(CMD_SLPOUT, 120);
        send(CMD_NORON, 10);
        send(CMD_DISPON, 10);
        return true;
    }

private:
    // One transfer for each command: the chip ignores all that follows a reset in the same transfer, and stays asleep.
    void send(uint8_t command, uint32_t wait_ms)
    {
        startWrite();
        write_command(command);
        endWrite();
        delay(wait_ms);
    }
};

struct Display : LGFX {
    bool init_st7789()
    {
        static lgfx::Bus_SPI bus;
        static PanelST7789 panel;
        static lgfx::Light_PWM backlight;
        static lgfx::Touch_XPT2046 touch;

        auto b = bus.config();
        b.spi_host = HSPI_HOST;
        b.freq_write = 40000000;
        b.dma_channel = SPI_DMA_CH_AUTO;
        b.pin_sclk = 14;
        b.pin_mosi = 13;
        b.pin_miso = 12;
        b.pin_dc = 2;
        b.spi_3wire = false;
        bus.config(b);
        panel.setBus(&bus);

        auto p = panel.config();
        p.pin_cs = 15;
        p.rgb_order = true;
        p.bus_shared = false;
        panel.config(p);

        auto l = backlight.config();
        l.pin_bl = 21;
        l.freq = 12000;
        l.pwm_channel = 7;
        backlight.config(l);
        panel.setLight(&backlight);

        auto t = touch.config();
        t.x_min = 300;
        t.x_max = 3900;
        t.y_min = 3700;
        t.y_max = 200;
        t.offset_rotation = 2; // half a turn from the picture, as in LovyanGFX's settings for its ST7789 version
        t.bus_shared = false;
        t.spi_host = -1; // software SPI
        t.pin_sclk = 25;
        t.pin_mosi = 32;
        t.pin_miso = 39;
        t.pin_cs = 33;
        touch.config(t);
        panel.setTouch(&touch);

        setPanel(&panel);
        return LGFX_Device::init_impl(true, true);
    }
};

static Display lcd;
static Preferences saved;
static uint8_t light;
static bool flipped;
static uint32_t last_line; // time of the last good line
static bool away = true;

static int rotation() { return flipped ? 3 : 1; }
static void check_touch();

static void flush(lv_disp_drv_t *drv, const lv_area_t *a, lv_color_t *px)
{
    lcd.pushImage(a->x1, a->y1, lv_area_get_width(a), lv_area_get_height(a), (lgfx::rgb565_t *)px);
    lv_disp_flush_ready(drv);
    check_touch(); // after each strip, because a new page takes about 100 ms and a tap can be shorter
}

static void hello() { Serial.println("CRABDASH 2"); }

static void read_serial()
{
    static char line[DASH_LINE_MAX + 2];
    static size_t length;
    static dash_model_t model;
    static dash_list_t list;
    static dash_badges_t badges;
    while (Serial.available()) {
        char c = Serial.read();
        if (c != '\n') {
            if (c != '\r' && length < sizeof line - 1) line[length++] = c; // a longer line is refused below
            continue;
        }
        line[length] = 0;
        length = 0;
        if (!strcmp(line, "?")) hello();
        if (dash_parse(line, &model)) dash_ui_show(&model);
        else if (dash_parse_list(line, &list)) dash_ui_show_list(&list);
        else if (dash_parse_badges(line, &badges)) dash_ui_show_badges(&badges);
        else continue;
        last_line = millis();
        away = false;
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

static void next_light(int steps)
{
    light = (light + steps) % sizeof LIGHT;
    saved.putUChar("light", light);
}

// A tap: the PC gets its place on the screen and selects the page. A touch of 1.5 s: the next brightness. A touch of
// 6 s: the old brightness again, and the picture upside down, for the other way to put the board on the desk.
static void check_touch()
{
    static uint32_t next, start, end;
    static bool before;
    static enum { NO, TOUCHED, LIGHTED, TURNED } state;
    static lgfx::touch_point_t finger; // where the pressure was highest: a light touch gives a wrong place
    uint32_t now = millis();
    if ((int32_t)(now - next) < 0) return;
    next = now + 20;
    lgfx::touch_point_t point;
    bool touched = !away && lcd.getTouch(&point);
    if (before && !touched) end = now;
    before = touched;
    if (touched && (state == NO || point.size > finger.size)) finger = point;
    if (!touched) {
        if (state == NO || now - end < GAP_MS) return; // a shorter gap is a bounce, not a second tap
        if (state == TOUCHED && !away && end - start >= TAP_MS) Serial.printf("TAP %d %d\n", finger.x, finger.y);
        state = NO;
    } else if (state == NO) {
        start = now;
        state = TOUCHED;
    } else if (state == TOUCHED && now - start >= HOLD_MS) {
        next_light(1);
        state = LIGHTED;
    } else if (state == LIGHTED && now - start >= TURN_MS) {
        next_light(sizeof LIGHT - 1);
        flipped = !flipped;
        saved.putBool("flipped", flipped);
        state = TURNED;
    }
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

    bool known = lcd.init();
    if (!known) lcd.init_st7789();
    lcd.setRotation(rotation());
    lcd.fillScreen(TFT_BLACK);
    // The power state is 38 when the chip is awake and shows the picture, 10 when it sleeps (white screen).
    Serial.printf("\ndisplay: %s, power %02x, %dx%d\n", known ? "LovyanGFX's settings" : "ST7789, own settings",
                  (unsigned)lcd.panel()->readCommand(0x0A, 0, 1), (int)lcd.width(), (int)lcd.height());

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
    if (lcd.getRotation() != rotation()) { // not in check_touch, which also runs in the middle of a picture
        lcd.setRotation(rotation());
        lv_obj_invalidate(lv_scr_act());
    }
    lv_timer_handler();
    delay(5);
}
