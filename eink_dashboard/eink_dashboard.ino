// Mock dashboard for Seeed 13.3" Spectra 6 ePaper on the EE02 driver board.
// All data is made up — this is just to see how the panel renders.
//
// Panel is 1200 (w) x 1600 (h), portrait. Six colors only:
// TFT_WHITE, TFT_BLACK, TFT_RED, TFT_GREEN, TFT_BLUE, TFT_YELLOW.
// A full refresh takes ~25-35 seconds and flashes — that's normal.

#include "TFT_eSPI.h"

EPaper epaper;

const int W = 1200;
const int H = 1600;
const int MARGIN = 40;

// ---------- small drawing helpers ----------

void drawCard(int x, int y, int w, int h, uint16_t accent) {
  epaper.fillRect(x, y, w, 12, accent);        // colored top stripe
  epaper.drawRect(x, y, w, h, TFT_BLACK);      // border
  epaper.drawRect(x + 1, y + 1, w - 2, h - 2, TFT_BLACK);
}

void drawDegree(int x, int y, int r, uint16_t color) {
  for (int i = 0; i < 4; i++) epaper.drawCircle(x, y, r - i, color);
}

void drawSun(int cx, int cy, int r) {
  epaper.fillCircle(cx, cy, r, TFT_YELLOW);
  epaper.drawCircle(cx, cy, r, TFT_BLACK);
  for (int i = 0; i < 12; i++) {
    float a = i * PI / 6.0;
    int x0 = cx + cos(a) * (r + 14), y0 = cy + sin(a) * (r + 14);
    int x1 = cx + cos(a) * (r + 44), y1 = cy + sin(a) * (r + 44);
    for (int dx = -2; dx <= 2; dx++)
      epaper.drawLine(x0 + dx, y0, x1 + dx, y1, TFT_YELLOW);
  }
}

// ---------- dashboard sections ----------

void drawHeader() {
  epaper.fillRect(0, 0, W, 150, TFT_BLACK);
  epaper.fillRect(0, 150, W, 10, TFT_RED);
  epaper.setTextColor(TFT_WHITE, TFT_BLACK);
  epaper.setTextDatum(ML_DATUM);
  epaper.setFreeFont(&FreeSansBold24pt7b);
  epaper.setTextSize(2);
  epaper.drawString("HOME DASHBOARD", MARGIN, 78);
  epaper.setTextSize(1);
  epaper.setTextDatum(MR_DATUM);
  epaper.setFreeFont(&FreeSans18pt7b);
  epaper.drawString("Sun, Aug 9", W - MARGIN, 60);
  epaper.drawString("09:41", W - MARGIN, 108);
}

void drawWeather() {
  int y = 210, h = 360;
  drawCard(MARGIN, y, W - 2 * MARGIN, h, TFT_YELLOW);
  drawSun(220, y + 190, 80);

  // big temperature: font 8 is digits-only, 75px, doubled to 150px
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  epaper.setTextDatum(TL_DATUM);
  epaper.setTextFont(8);
  epaper.setTextSize(2);
  epaper.drawString("27", 430, y + 60);
  drawDegree(660, y + 80, 16, TFT_BLACK);

  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.setTextSize(1);
  epaper.drawString("Sunny", 430, y + 240);
  epaper.setFreeFont(&FreeSans12pt7b);
  epaper.drawString("Feels like 29", 430, y + 290);

  epaper.setTextColor(TFT_RED, TFT_WHITE);
  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.drawString("H 31", 850, y + 120);
  epaper.setTextColor(TFT_BLUE, TFT_WHITE);
  epaper.drawString("L 19", 850, y + 200);
}

void drawStatCards() {
  int y = 640, h = 250;
  int gap = 30;
  int cw = (W - 2 * MARGIN - 2 * gap) / 3;
  const char* labels[3] = { "HUMIDITY", "WIND", "AIR QUALITY" };
  const char* values[3] = { "54%", "12 km/h", "GOOD" };
  uint16_t accents[3]  = { TFT_BLUE, TFT_GREEN, TFT_GREEN };

  for (int i = 0; i < 3; i++) {
    int x = MARGIN + i * (cw + gap);
    drawCard(x, y, cw, h, accents[i]);
    epaper.setTextDatum(MC_DATUM);
    epaper.setTextColor(TFT_BLACK, TFT_WHITE);
    epaper.setFreeFont(&FreeSans12pt7b);
    epaper.setTextSize(1);
    epaper.drawString(labels[i], x + cw / 2, y + 60);
    epaper.setTextColor(accents[i], TFT_WHITE);
    epaper.setFreeFont(&FreeSansBold24pt7b);
    epaper.drawString(values[i], x + cw / 2, y + 155);
  }
}

void drawAgenda() {
  int y = 950;
  epaper.setTextDatum(TL_DATUM);
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.setTextSize(1);
  epaper.drawString("TODAY", MARGIN, y);
  epaper.fillRect(MARGIN, y + 45, 160, 8, TFT_RED);

  const char* times[4] = { "09:00", "12:30", "15:00", "19:45" };
  const char* items[4] = { "Team standup", "Lunch with Anna",
                           "Design review", "Milan vs Inter" };
  uint16_t marks[4]   = { TFT_BLUE, TFT_YELLOW, TFT_GREEN, TFT_RED };

  for (int i = 0; i < 4; i++) {
    int ry = y + 90 + i * 70;
    epaper.fillRect(MARGIN, ry, 28, 28, marks[i]);
    epaper.drawRect(MARGIN, ry, 28, 28, TFT_BLACK);
    epaper.setFreeFont(&FreeSansBold12pt7b);
    epaper.drawString(times[i], MARGIN + 60, ry);
    epaper.setFreeFont(&FreeSans12pt7b);
    epaper.drawString(items[i], MARGIN + 220, ry);
  }
}

void drawEnergyChart() {
  int y = 1330;
  epaper.setTextDatum(TL_DATUM);
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.setTextSize(1);
  epaper.drawString("ENERGY THIS WEEK (kWh)", MARGIN, y);

  int baseY = 1540, chartH = 130;
  int vals[7] = { 12, 18, 9, 22, 15, 26, 20 };
  const char* days[7] = { "M", "T", "W", "T", "F", "S", "S" };
  int maxV = 26;
  int bw = 90, gap = (W - 2 * MARGIN - 7 * bw) / 6;

  for (int i = 0; i < 7; i++) {
    int x = MARGIN + i * (bw + gap);
    int bh = (int)((float)vals[i] / maxV * chartH);
    uint16_t c = (vals[i] == maxV) ? TFT_RED : TFT_BLUE;
    epaper.fillRect(x, baseY - bh, bw, bh, c);
    epaper.setTextDatum(BC_DATUM);
    epaper.setFreeFont(&FreeSans9pt7b);
    epaper.drawString(String(vals[i]), x + bw / 2, baseY - bh - 6);
    epaper.setTextDatum(TC_DATUM);
    epaper.drawString(days[i], x + bw / 2, baseY + 10);
  }
  epaper.drawLine(MARGIN, baseY, W - MARGIN, baseY, TFT_BLACK);
  epaper.drawLine(MARGIN, baseY + 1, W - MARGIN, baseY + 1, TFT_BLACK);
}

// ---------- main ----------

void setup() {
  Serial.begin(115200);
  Serial.println("EPaper init...");
  epaper.begin();

  Serial.println("Drawing frame...");
  epaper.fillScreen(TFT_WHITE);
  drawHeader();
  drawWeather();
  drawStatCards();
  drawAgenda();
  drawEnergyChart();

  Serial.println("Refreshing panel (~30 s, it will flash — normal)...");
  epaper.update();
  Serial.println("Done. Panel keeps the image even without power.");
  epaper.sleep();
}

void loop() {}
