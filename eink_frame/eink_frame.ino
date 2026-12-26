// Gift frame firmware for Seeed EE02 + 13.3" Spectra 6 — ALWAYS-ON, LONG-POLL.
//
// The frame stays powered (USB-C) and holds a long-poll against the server:
// GET /api/wait/<mode>?ver=<current> simply doesn't answer until that mode's
// content changes (or ~25 s pass, then it re-asks). Detection latency is ~1 s
// for messages and ~5 s for Spotify — the 30 s ink refresh is the only wait.
//
// The long-poll runs in its own FreeRTOS task (core 0) so the main loop
// (core 1) keeps buttons responsive even while a request is parked.
// Each mode's last frame is cached in PSRAM (mirrored to FATFS for power-cut
// restore), so switching modes starts redrawing in ~1 s.
//
// Buttons (EE02 user keys, active low, interrupt-driven):
//   GPIO 3  PREV : previous mode
//   GPIO 5  NEXT : next mode
//   GPIO 2  OK   : photo mode -> next photo; other modes -> force refresh
// The user LED lights whenever the frame is busy.

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <FFat.h>
#include <Preferences.h>
#include <WebServer.h>
#include <DNSServer.h>
#include "frame_qrcode.h"
#include "TFT_eSPI.h"
#include "config.h"
#include "version.h"

// config.h only supplies first-boot defaults. Wi-Fi, server address and
// access code are stored on the frame (NVS) and can be changed from the
// setup page, so one firmware build fits every frame.
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASS
#define WIFI_PASS ""
#endif
#ifndef SERVER_URL
#define SERVER_URL ""
#endif
#ifndef AUTH_TOKEN
#define AUTH_TOKEN ""
#endif

// Wi-Fi provisioning hotspot (shown on-panel via QR when Wi-Fi is unreachable)
#ifndef AP_SSID
#define AP_SSID "GiftFrame-Setup"
#endif
#ifndef AP_PASS
#define AP_PASS "giftframe"   // 8+ chars; override in config.h
#endif

#define BTN_OK   2
#define BTN_PREV 3
#define BTN_NEXT 5
#ifndef LED_BUILTIN
#define LED_BUILTIN 21
#endif
#define LED_ON  LOW   // XIAO user LED is active low
#define LED_OFF HIGH

static const char *MODES[] = {"dashboard", "spotify", "message", "photo"};
static const int  N_MODES  = 4;
static const size_t FRAME_BYTES = 1200UL * 1600UL / 2;

EPaper epaper;
bool panelInited = false;
bool panelAsleep = false;

volatile int gMode = 0;
uint8_t *ramCache[N_MODES] = {};   // PSRAM copy of each mode's last frame
bool     ramValid[N_MODES] = {};
String   ramVer[N_MODES];          // content version each frame was built from

SemaphoreHandle_t stateMux;        // guards ramVer + poll results
String pollVer, pollOv;            // long-poll results for the main loop
volatile bool pollReady = false;
volatile uint32_t pollGen = 0;     // bumped on mode switch: invalidates results

String gServer, gToken;             // set once in setup(), read-only afterwards

volatile uint32_t btnMask = 0;
uint32_t lastBtnMs = 0;
bool ffatOk = false;

void IRAM_ATTR isrOk()   { btnMask |= 1 << 0; }
void IRAM_ATTR isrPrev() { btnMask |= 1 << 1; }
void IRAM_ATTR isrNext() { btnMask |= 1 << 2; }

// ---------- panel ----------

void showFrame(const uint8_t *buf) {
  digitalWrite(LED_BUILTIN, LED_ON);
  if (!panelInited) { epaper.begin(); panelInited = true; }
  else if (panelAsleep) { epaper.wake(); }
  panelAsleep = false;
  epaper.pushImage(0, 0, 1200, 1600, (uint16_t *)buf);
  epaper.update();            // blocks ~30 s while the ink settles
  epaper.sleep();
  panelAsleep = true;
}

// ---------- caches ----------

String cachePath(int m) { return String("/f_") + MODES[m] + ".bin"; }
String verPath(int m)   { return String("/f_") + MODES[m] + ".ver"; }

uint8_t *modeBuf(int m) {
  if (!ramCache[m]) ramCache[m] = (uint8_t *)ps_malloc(FRAME_BYTES);
  return ramCache[m];
}

String getVer(int m) {
  xSemaphoreTake(stateMux, portMAX_DELAY);
  String v = ramVer[m];
  xSemaphoreGive(stateMux);
  return v;
}

void setVer(int m, const String &v) {
  xSemaphoreTake(stateMux, portMAX_DELAY);
  ramVer[m] = v;
  xSemaphoreGive(stateMux);
}

bool loadCacheFromFlash(int m) {
  if (!ffatOk || ramValid[m]) return ramValid[m];
  File f = FFat.open(cachePath(m));
  if (!f || f.size() != FRAME_BYTES) { if (f) f.close(); return false; }
  uint8_t *buf = modeBuf(m);
  if (!buf) { f.close(); return false; }
  bool ok = (f.read(buf, FRAME_BYTES) == FRAME_BYTES);
  f.close();
  if (ok) {
    File v = FFat.open(verPath(m));
    if (v) { setVer(m, v.readString()); v.close(); }
    ramValid[m] = true;
  }
  return ok;
}

void saveCacheToFlash(int m) {
  if (!ffatOk || !ramValid[m]) return;
  File f = FFat.open(cachePath(m), FILE_WRITE);
  if (f) { f.write(ramCache[m], FRAME_BYTES); f.close(); }
  File v = FFat.open(verPath(m), FILE_WRITE);
  if (v) { v.print(getVer(m)); v.close(); }
}

// ---------- server helpers ----------

// Mozilla's list of certificate authorities, already linked into the ESP32
// core. HTTPS servers are checked against it unless TLS_INSECURE is defined
// in config.h (for a private or self-signed certificate).
extern const uint8_t caBundleStart[] asm("_binary_x509_crt_bundle_start");
extern const uint8_t caBundleEnd[]   asm("_binary_x509_crt_bundle_end");

// A certificate is only valid between two dates, so the frame needs the
// date. Asks internet time servers; keeps syncing in the background if the
// first answer is slow.
void syncClock() {
  configTime(0, 0, "pool.ntp.org", "time.cloudflare.com", "time.google.com");
  uint32_t t0 = millis();
  while (time(nullptr) < 1700000000 && millis() - t0 < 10000) delay(200);
  Serial.printf("clock %s\n", time(nullptr) < 1700000000 ? "not set yet" : "set");
}

// last problem reaching the server, kept across restarts and shown on the
// setup page so a failed certificate check does not look like a dead frame
String gNetErr;

void noteNetResult(int code, WiFiClientSecure &sec) {
  String err;
  if (code < 0) {
    char buf[96] = "";
    if (gServer.startsWith("https")) sec.lastError(buf, sizeof(buf));
    if (time(nullptr) < 1700000000 && gServer.startsWith("https"))
      err = "the frame could not get the date from the internet";
    else if (strlen(buf)) err = String("secure connection failed: ") + buf;
    else err = "no answer from the server";
  } else if (code == 401) {
    err = "the server refused the device code";
  } else if (code != 200 && code != 304) {
    err = "the server answered with error " + String(code);
  }
  if (err == gNetErr) return;
  gNetErr = err;
  Serial.printf("server link: %s\n", err.length() ? err.c_str() : "ok");
  Preferences pr;
  pr.begin("srv", false);
  pr.putString("err", err);
  pr.end();
}

bool httpBegin(HTTPClient &http, WiFiClientSecure &sec, WiFiClient &plain,
               const String &url) {
  http.setTimeout(30000);
  bool ok;
  if (url.startsWith("https")) {
#ifdef TLS_INSECURE
    sec.setInsecure();
#else
    sec.setCACertBundle(caBundleStart, caBundleEnd - caBundleStart);
#endif
    ok = http.begin(sec, url);
  } else {
    ok = http.begin(plain, url);
  }
  if (ok) {
    http.addHeader("X-Token", gToken);
    http.addHeader("X-Device", "1");
    http.addHeader("X-FW", String(FW_VERSION));
    // for the web app's status line: how well the frame hears the Wi-Fi
    http.addHeader("X-RSSI", String(WiFi.RSSI()));
    String ssid = WiFi.SSID();
    for (size_t i = 0; i < ssid.length(); i++)
      if (ssid[i] < 0x20 || ssid[i] > 0x7e) ssid[i] = '?';
    http.addHeader("X-SSID", ssid);
  }
  return ok;
}

String jsonField(const String &body, const String &key) {
  int k = body.indexOf("\"" + key + "\":\"");
  if (k < 0) return "";
  k += key.length() + 4;
  int e = body.indexOf('"', k);
  return e > k ? body.substring(k, e) : "";
}

int modeIndex(const String &name) {
  for (int i = 0; i < N_MODES; i++)
    if (name == MODES[i]) return i;
  return -1;
}

// one-shot version check (used after cache redraws)
bool getVersionNow(int mode, String &ver, String &override_) {
  HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
  if (!httpBegin(http, sec, plain,
                 gServer + "/api/version/" + MODES[mode])) return false;
  int code = http.GET();
  if (code != 200) { http.end(); return false; }
  String body = http.getString();
  http.end();
  ver = jsonField(body, "version");
  override_ = jsonField(body, "override");
  return ver.length() > 0;
}

// pulls the body of an already-issued GET into buf; true if complete
bool downloadBody(HTTPClient &http, uint8_t *buf) {
  WiFiClient *stream = http.getStreamPtr();
  size_t got = 0;
  uint32_t lastData = millis();
  while (got < FRAME_BYTES && millis() - lastData < 15000) {
    size_t avail = stream->available();
    if (avail) {
      got += stream->readBytes(buf + got, min(avail, FRAME_BYTES - got));
      lastData = millis();
    } else {
      delay(5);
    }
  }
  return got == FRAME_BYTES;
}

// long-press pages, drawn by the server. "access": QR of the family invite
// link (or of the first-time setup link while the frame has no owner).
// "reset": QR of a one-time link to choose a new owner password.
// Doesn't touch gMode or the caches: the next button press / content change redraws.
void showAccessPage(const char *page) {
  Serial.printf("long press -> %s QR page\n", page);
  digitalWrite(LED_BUILTIN, LED_ON);
  HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
  if (!httpBegin(http, sec, plain, gServer + "/api/frame/" + page)) return;
  if (http.GET() != 200) { http.end(); return; }
  uint8_t *buf = (uint8_t *)ps_malloc(FRAME_BYTES);
  if (!buf) { http.end(); return; }
  bool ok = downloadBody(http, buf);
  http.end();
  if (ok) showFrame(buf);
  free(buf);
}

// downloads current mode's frame, displays it, updates caches.
bool fetchFrame(const char *nav) {
  digitalWrite(LED_BUILTIN, LED_ON);
  String url = gServer + "/api/frame/" + MODES[gMode];
  if (nav) url += String("?nav=") + nav;

  HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
  if (!httpBegin(http, sec, plain, url)) return false;
  const char *keep[] = {"X-Active-Mode"};
  http.collectHeaders(keep, 1);

  int code = http.GET();
  Serial.printf("GET %s -> %d\n", url.c_str(), code);
  int active = modeIndex(http.header("X-Active-Mode"));
  if (active >= 0) gMode = active;   // e.g. a message hijacked this fetch
  if (code != 200) { http.end(); return false; }

  uint8_t *buf = modeBuf(gMode);
  if (!buf) { http.end(); return false; }
  bool ok = downloadBody(http, buf);
  http.end();
  if (!ok) return false;

  ramValid[gMode] = true;
  showFrame(buf);

  String ver, ov;
  setVer(gMode, getVersionNow(gMode, ver, ov) ? ver : String(""));
  saveCacheToFlash(gMode);
  return true;
}

// ---------- long-poll task (core 0) ----------

void pollTask(void *) {
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) { vTaskDelay(pdMS_TO_TICKS(1000)); continue; }
    if (pollReady) { vTaskDelay(pdMS_TO_TICKS(100)); continue; }  // main hasn't consumed yet

    uint32_t gen = pollGen;
    int m = gMode;
    String url = gServer + "/api/wait/" + MODES[m] + "?ver=" + getVer(m);

    HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
    if (!httpBegin(http, sec, plain, url)) { vTaskDelay(pdMS_TO_TICKS(3000)); continue; }
    http.setTimeout(40000);  // server holds up to ~25 s
    int code = http.GET();
    noteNetResult(code, sec);
    if (code == 200) {
      String body = http.getString();
      http.end();
      if (gen == pollGen) {  // ignore results for a mode we already left
        xSemaphoreTake(stateMux, portMAX_DELAY);
        pollVer = jsonField(body, "version");
        pollOv  = jsonField(body, "override");
        xSemaphoreGive(stateMux);
        pollReady = true;
      }
    } else {
      http.end();
      Serial.printf("wait -> %d\n", code);
      vTaskDelay(pdMS_TO_TICKS(3000));
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

// ---------- wifi provisioning ----------

void drawQR(const char *text, int cx, int top, int scale) {
  QRCode qr;
  uint8_t qbuf[qrcode_getBufferSize(4)];
  qrcode_initText(&qr, qbuf, 4, ECC_MEDIUM, text);
  int ox = cx - (qr.size * scale) / 2;
  for (int y = 0; y < qr.size; y++)
    for (int x = 0; x < qr.size; x++)
      if (qrcode_getModule(&qr, x, y))
        epaper.fillRect(ox + x * scale, top + y * scale, scale, scale, TFT_BLACK);
}

void drawProvisionScreen(const String &staSsid, bool manual) {
  if (!panelInited) { epaper.begin(); panelInited = true; }
  else if (panelAsleep) { epaper.wake(); panelAsleep = false; }
  epaper.fillScreen(TFT_WHITE);
  epaper.fillRect(0, 0, 1200, 120, TFT_RED);
  epaper.setTextDatum(ML_DATUM);
  epaper.setTextColor(TFT_WHITE, TFT_RED);
  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.setTextSize(2);
  epaper.drawString("Frame setup", 40, 60);
  epaper.setTextSize(1);
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);

  epaper.drawString("1)  Scan to join the frame's setup network", 60, 200);
  drawQR(("WIFI:T:WPA;S:" AP_SSID ";P:" AP_PASS ";;"), 600, 260, 12);
  epaper.setFreeFont(&FreeSans12pt7b);
  epaper.drawString("network: " AP_SSID "   password: " AP_PASS, 60, 720);

  epaper.setFreeFont(&FreeSansBold18pt7b);
  epaper.drawString("2)  A setup page opens - fill it in", 60, 830);
  drawQR("http://192.168.4.1", 600, 890, 12);
  epaper.setFreeFont(&FreeSans12pt7b);
  epaper.drawString("(if nothing opens, scan this or visit http://192.168.4.1)", 60, 1350);
  if (manual) {
    epaper.drawString("The frame restarts by itself after 15 minutes.", 60, 1430);
    epaper.drawString("Press any button to leave setup right now.", 60, 1490);
  } else {
    epaper.drawString("Still retrying \"" + staSsid + "\" every 3 min.", 60, 1430);
    epaper.drawString("Press any button to retry right now.", 60, 1490);
  }
  epaper.update();
  epaper.sleep();
  panelAsleep = true;
}

String htmlEsc(const String &in) {
  String s = in;
  s.replace("&", "&amp;"); s.replace("<", "&lt;"); s.replace(">", "&gt;");
  s.replace("\"", "&quot;"); s.replace("'", "&#39;");
  return s;
}

String provisionForm(const String &options, const String &curSsid) {
  String keep = curSsid.length()
      ? "<option value=''>keep current: " + htmlEsc(curSsid) + "</option>" : "";
  String nets = options.length()
      ? "<label>Network (2.4 GHz only)</label><select name=ssid>" + keep + options + "</select>"
      : "<p style='color:#c00;font-weight:700'>No networks found. "
        "<a href='/rescan'>Scan again</a> or type the name below.</p>";
  return "<!DOCTYPE html><html><head><meta name=viewport content='width=device-width,initial-scale=1'>"
         "<title>Gift Frame setup</title><style>body{font-family:sans-serif;max-width:420px;"
         "margin:30px auto;padding:0 16px}select,input,button{width:100%;font-size:17px;"
         "padding:12px;margin:6px 0;box-sizing:border-box}button{background:#e11d48;"
         "color:#fff;border:none;border-radius:8px;font-weight:700}"
         "a.rescan{display:block;text-align:center;margin:10px 0;color:#c00}</style></head><body>"
         "<h2>Wi-Fi</h2><form method=POST action=/save>"
         + nets +
         "<label>or type the network name</label><input name=ssid2 placeholder='(optional)'>"
         "<label>Password</label><input name=pass type=password>"
         "<h2>Server</h2>"
         "<label>Server address</label><input name=url inputmode=url autocapitalize=off "
         "placeholder='https://frame.example.org' value='" + htmlEsc(gServer) + "'>"
         "<label>Device code</label><input name=token autocapitalize=off autocomplete=off "
         "placeholder='" + String(gToken.length() ? "(leave empty to keep the current one)"
                                                  : "the server's GIFT_TOKEN") + "'>"
         "<button>Save & restart</button></form>"
         + (gNetErr.length() ? "<p style='color:#a00'>Last problem reaching the server: "
                               + htmlEsc(gNetErr) + ".</p>" : String(""))
         +
         "<a class=rescan href='/rescan'>&#8635; rescan networks</a>"
         "<p style='color:#666;font-size:13px'>Note: the frame only sees 2.4 GHz networks. "
         "If the setup screen comes back a minute after saving, the password was wrong "
         "or the network is unreachable.</p></body></html>";
}

String scanOptions() {
  WiFi.scanDelete();
  int n = WiFi.scanNetworks();
  for (int tries = 0; n <= 0 && tries < 2; tries++) {
    delay(400);
    n = WiFi.scanNetworks();
  }
  Serial.printf("scan found %d networks\n", n);
  String options;
  for (int i = 0; i < n && i < 25; i++) {
    if (WiFi.SSID(i).length())
      options += "<option>" + WiFi.SSID(i) + "</option>";
  }
  return options;
}

void saveServer(const String &url, const String &token) {
  Preferences pr;
  pr.begin("srv", false);
  pr.putString("url", url);
  pr.putString("token", token);
  pr.end();
}

// stored settings win; config.h values are copied in once, on first boot,
// so a later firmware build with different defaults changes nothing
void loadSettings(String &ssid, String &pass) {
  Preferences pr;
  pr.begin("wifi", false);
  if (!pr.isKey("ssid") && strlen(WIFI_SSID)) {
    pr.putString("ssid", WIFI_SSID);
    pr.putString("pass", WIFI_PASS);
  }
  ssid = pr.getString("ssid", "");
  pass = pr.getString("pass", "");
  pr.end();
  pr.begin("srv", false);
  if (!pr.isKey("url") && strlen(SERVER_URL)) pr.putString("url", SERVER_URL);
  if (!pr.isKey("token") && strlen(AUTH_TOKEN)) pr.putString("token", AUTH_TOKEN);
  gServer = pr.getString("url", "");
  gToken = pr.getString("token", "");
  gNetErr = pr.getString("err", "");
  pr.end();
}

void saveCreds(const String &s, const String &p) {
  Preferences pr;
  pr.begin("wifi", false);
  pr.putString("ssid", s);
  pr.putString("pass", p);
  pr.end();
}

// blocks forever; exits only via ESP.restart().
// manual = setup was asked for (OK held at power-on) or settings are missing:
// no background retry of the saved Wi-Fi, just a 15-minute timeout.
void provisioningMode(const String &staSsid, const String &staPass, bool manual) {
  Serial.println("entering provisioning mode");
  // stop the failed STA attempt FIRST — scanning during a connect attempt
  // returns zero networks (the empty-dropdown bug)
  WiFi.mode(WIFI_AP_STA);
  WiFi.disconnect(true);
  delay(300);
  String options = scanOptions();   // scan before the AP goes busy
  WiFi.softAP(AP_SSID, AP_PASS);

  drawProvisionScreen(staSsid, manual);

  WebServer server(80);
  DNSServer dns;
  dns.start(53, "*", WiFi.softAPIP());   // captive portal: any URL -> us
  bool saved = false;
  server.on("/", [&]() { server.send(200, "text/html", provisionForm(options, staSsid)); });
  server.on("/rescan", [&]() {
    options = scanOptions();
    server.sendHeader("Location", "/", true);
    server.send(302, "text/plain", "");
  });
  server.on("/save", HTTP_POST, [&]() {
    String s = server.arg("ssid2");
    s.trim();
    if (!s.length()) s = server.arg("ssid");
    bool keepWifi = !s.length() && staSsid.length() && staSsid != AP_SSID;
    if (keepWifi) s = staSsid;       // "keep current" chosen
    if (!s.length() || s == AP_SSID) {
      server.send(200, "text/html",
                  "<h2 style='font-family:sans-serif'>That's the frame's own setup "
                  "network.</h2><p style='font-family:sans-serif'>Enter your <b>home "
                  "Wi-Fi</b> name and password instead. <a href='/'>Back</a></p>");
      return;
    }
    String url = server.arg("url"), token = server.arg("token");
    url.trim(); token.trim();
    while (url.endsWith("/")) url.remove(url.length() - 1);
    if (url.length() && !url.startsWith("http")) url = "https://" + url;
    if (!url.length()) url = gServer;
    if (!token.length()) token = gToken;
    if (!url.length() || !token.length()) {
      server.send(200, "text/html",
                  "<h2 style='font-family:sans-serif'>Server details missing.</h2>"
                  "<p style='font-family:sans-serif'>Enter the server address and the "
                  "device code. <a href='/'>Back</a></p>");
      return;
    }
    // "keep current" with a password typed = same network, new password
    if (!keepWifi || server.arg("pass").length()) saveCreds(s, server.arg("pass"));
    saveServer(url, token);
    server.send(200, "text/html",
                "<h2 style='font-family:sans-serif'>Saved! Trying to join &quot;" + s +
                "&quot;...</h2><p style='font-family:sans-serif'>The frame restarts now. "
                "If the setup screen returns in about a minute, the password was wrong "
                "or the network is unreachable (2.4 GHz only).</p>");
    saved = true;
  });
  server.onNotFound([&]() {
    server.sendHeader("Location", "http://192.168.4.1/", true);
    server.send(302, "text/plain", "");
  });
  server.begin();

  uint32_t lastRetry = millis();
  btnMask = 0;   // ignore presses made while the screen was drawing
  for (;;) {
    dns.processNextRequest();
    server.handleClient();
    if (saved) { delay(1500); ESP.restart(); }
    if (manual) {
      if (btnMask || millis() - lastRetry > 15UL * 60UL * 1000UL) ESP.restart();
      delay(10);
      continue;
    }
    if (btnMask) { btnMask = 0; lastRetry = millis() - 300000; }  // button = retry now
    if (millis() - lastRetry > 180000) {   // maybe the router just came back
      lastRetry = millis();
      Serial.println("provisioning: retrying saved wifi...");
      WiFi.begin(staSsid.c_str(), staPass.c_str());
      uint32_t t0 = millis();
      while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
        dns.processNextRequest();
        server.handleClient();
        delay(100);
      }
      if (WiFi.status() == WL_CONNECTED) ESP.restart();
    }
    delay(10);
  }
}

// ---------- buttons / mode logic (core 1) ----------

void syncAfterCacheShow() {
  String ver, ov;
  if (!getVersionNow(gMode, ver, ov)) return;
  int ovIdx = modeIndex(ov);
  if (ovIdx >= 0 && ovIdx != gMode) { gMode = ovIdx; pollGen++; fetchFrame(nullptr); }
  else if (ver != getVer(gMode)) fetchFrame(nullptr);
}

void switchMode(int dir) {
  gMode = (gMode + dir + N_MODES) % N_MODES;
  pollGen++;              // in-flight long-poll now belongs to the old mode
  pollReady = false;
  Serial.printf("mode -> %s\n", MODES[gMode]);
  bool spotify = (String(MODES[gMode]) == "spotify");
  if (!spotify && (ramValid[gMode] || loadCacheFromFlash(gMode))) {
    showFrame(ramCache[gMode]);   // instant redraw from cache
    syncAfterCacheShow();         // then verify it's still current
  } else {
    fetchFrame(nullptr);
  }
}

void handleButtons() {
  uint32_t mask = btnMask;
  if (!mask) return;
  btnMask = 0;
  if (millis() - lastBtnMs < 400) return;   // debounce / double-trigger guard
  lastBtnMs = millis();

  // held ~1.2 s (any button) -> show the invite QR page instead.
  // OK held 8 s -> one-time QR to choose a new owner password: whoever can
  // reach the frame's buttons can take it over, by design.
  int pin = (mask & (1 << 2)) ? BTN_NEXT : ((mask & (1 << 1)) ? BTN_PREV : BTN_OK);
  uint32_t t0 = millis();
  bool longPress = false, resetPress = false;
  while (digitalRead(pin) == LOW) {
    uint32_t held = millis() - t0;
    if (held >= 1200) longPress = true;
    if (pin != BTN_OK && longPress) break;
    if (held >= 8000) { resetPress = true; break; }
    delay(10);
  }
  if (longPress) {
    showAccessPage(resetPress ? "reset" : "access");
    btnMask = 0;   // swallow any release bounce
    return;
  }

  if (mask & (1 << 2))      switchMode(+1);
  else if (mask & (1 << 1)) switchMode(-1);
  else if (mask & (1 << 0)) {
    if (String(MODES[gMode]) == "photo") fetchFrame("next");
    else fetchFrame(nullptr);
  }
}

// ---------- main ----------

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LED_ON);

  pinMode(BTN_OK, INPUT_PULLUP);
  pinMode(BTN_PREV, INPUT_PULLUP);
  pinMode(BTN_NEXT, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(BTN_OK), isrOk, FALLING);
  attachInterrupt(digitalPinToInterrupt(BTN_PREV), isrPrev, FALLING);
  attachInterrupt(digitalPinToInterrupt(BTN_NEXT), isrNext, FALLING);

  stateMux = xSemaphoreCreateMutex();
  ffatOk = FFat.begin(true);
  otaBoot();

  String ssid, pass;
  loadSettings(ssid, pass);

  // setup page on request (OK held for 2 s at power-on) or when something
  // is missing: no Wi-Fi saved, the setup hotspot saved as the home network
  // by mistake, or no server address / access code yet
  bool wantSetup = false;
  if (digitalRead(BTN_OK) == LOW) {
    uint32_t t = millis();
    while (digitalRead(BTN_OK) == LOW && millis() - t < 2000) delay(20);
    wantSetup = millis() - t >= 2000;
  }
  btnMask = 0;
  if (wantSetup || !ssid.length() || ssid == AP_SSID ||
      !gServer.length() || !gToken.length())
    provisioningMode(ssid, pass, true);   // never returns

  // show the last known frame immediately while Wi-Fi comes up
  if (loadCacheFromFlash(gMode)) showFrame(ramCache[gMode]);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);   // low-latency beats modem power saving here
  WiFi.begin(ssid.c_str(), pass.c_str());
  Serial.printf("connecting to %s...\n", ssid.c_str());
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 25000) delay(200);
  if (WiFi.status() != WL_CONNECTED)
    provisioningMode(ssid, pass, false);   // never returns (restarts when fixed)

  if (gServer.startsWith("https")) syncClock();
  xTaskCreatePinnedToCore(pollTask, "poll", 16384, nullptr, 1, nullptr, 0);
}

void loop() {
  static uint32_t lastTry = 0, downSince = 0;
  if (WiFi.status() != WL_CONNECTED) {
    if (!downSince) downSince = millis();
    // 15 min without Wi-Fi: reboot -> lands in provisioning if creds are stale
    if (millis() - downSince > 15UL * 60UL * 1000UL) ESP.restart();
    if (millis() - lastTry > 15000) { WiFi.reconnect(); lastTry = millis(); }
    delay(100);
    return;
  }
  downSince = 0;

  handleButtons();
  otaLoop();

  if (pollReady) {
    xSemaphoreTake(stateMux, portMAX_DELAY);
    String v = pollVer, ov = pollOv;
    xSemaphoreGive(stateMux);
    pollReady = false;

    int ovIdx = modeIndex(ov);
    if (ovIdx >= 0 && ovIdx != gMode) {       // a message wants the screen
      Serial.printf("override -> %s\n", ov.c_str());
      gMode = ovIdx;
      pollGen++;
      fetchFrame(nullptr);
    } else if (v.length() && v != getVer(gMode)) {
      Serial.printf("%s changed -> fetching\n", MODES[gMode]);
      fetchFrame(nullptr);
    }
  }

  digitalWrite(LED_BUILTIN, LED_OFF);
  delay(30);
}
