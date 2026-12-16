// Over-the-air firmware update.
//
// The frame asks the server for the newest firmware (GET /api/firmware) at
// boot and every 6 hours. A newer build is downloaded into the spare app
// slot and installed only if its ECDSA P-256 signature matches the public
// key compiled in from config.h (OTA_PUBLIC_KEY) — so neither the network
// nor the server can push firmware you did not sign.
//
// Safety net: a freshly installed build must reach the server within 10
// minutes of booting, otherwise the frame rolls back to the previous build
// and skips that version from then on.
//
// OTA is compiled out when OTA_PUBLIC_KEY is not defined.

#ifdef OTA_PUBLIC_KEY

#include <Update.h>
#include <esp_ota_ops.h>
#include <esp_timer.h>
#include "mbedtls/pk.h"
#include "mbedtls/sha256.h"

#define OTA_CHECK_MS    (6UL * 60UL * 60UL * 1000UL)
#define OTA_RETRY_MS    (60UL * 1000UL)
#define OTA_CONFIRM_US  (10ULL * 60ULL * 1000000ULL)

static bool otaPending = false;          // running build awaits confirmation
static esp_timer_handle_t otaTimer = nullptr;
static uint32_t otaNextMs = 0;

static void otaDeadline(void *) {
  // the new build never reached the server: go back to the previous one
  esp_ota_mark_app_invalid_rollback_and_reboot();
}

void otaBoot() {
  const esp_partition_t *run = esp_ota_get_running_partition();
  esp_ota_img_states_t st;
  if (esp_ota_get_state_partition(run, &st) == ESP_OK &&
      st == ESP_OTA_IMG_PENDING_VERIFY) {
    otaPending = true;
    esp_timer_create_args_t args = {};
    args.callback = otaDeadline;
    args.name = "ota";
    if (esp_timer_create(&args, &otaTimer) == ESP_OK)
      esp_timer_start_once(otaTimer, OTA_CONFIRM_US);
  }
  Preferences pr;
  pr.begin("ota", false);
  int tried = pr.getInt("try", 0);
  if (tried > FW_VERSION) {       // we are the old build again: it rolled back
    pr.putInt("bad", tried);
    pr.remove("try");
    Serial.printf("ota: build %d rolled back, skipping it\n", tried);
  }
  pr.end();
  Serial.printf("firmware build %d%s\n", FW_VERSION, otaPending ? " (unconfirmed)" : "");
}

static void otaConfirm() {
  if (!otaPending) return;
  if (otaTimer) esp_timer_stop(otaTimer);
  esp_ota_mark_app_valid_cancel_rollback();
  otaPending = false;
  Preferences pr;
  pr.begin("ota", false);
  pr.remove("try");
  pr.end();
  Serial.println("ota: new build confirmed");
}

static int hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static bool otaSignatureOk(const uint8_t *hash, const String &sigHex) {
  uint8_t sig[80];
  size_t n = sigHex.length() / 2;
  if (!n || (sigHex.length() & 1) || n > sizeof(sig)) return false;
  for (size_t i = 0; i < n; i++) {
    int hi = hexNibble(sigHex[2 * i]), lo = hexNibble(sigHex[2 * i + 1]);
    if (hi < 0 || lo < 0) return false;
    sig[i] = (hi << 4) | lo;
  }
  static const char key[] = OTA_PUBLIC_KEY;
  mbedtls_pk_context pk;
  mbedtls_pk_init(&pk);
  bool ok = mbedtls_pk_parse_public_key(&pk, (const unsigned char *)key, sizeof(key)) == 0 &&
            mbedtls_pk_verify(&pk, MBEDTLS_MD_SHA256, hash, 32, sig, n) == 0;
  mbedtls_pk_free(&pk);
  return ok;
}

static bool otaInstall(int ver, size_t size, const String &sigHex) {
  Serial.printf("ota: downloading build %d (%u bytes)\n", ver, (unsigned)size);
  HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
  if (!httpBegin(http, sec, plain,
                 gServer + "/api/firmware/bin?v=" + String(ver))) return false;
  int code = http.GET();
  if (code != 200 || http.getSize() != (int)size) {
    Serial.printf("ota: download refused (%d)\n", code);
    http.end();
    return false;
  }
  if (!Update.begin(size)) { http.end(); return false; }

  // the signature covers "giftframe-fw:<build>:" + the image, so an old
  // signed image cannot be passed off as a newer build
  mbedtls_sha256_context sha;
  mbedtls_sha256_init(&sha);
  mbedtls_sha256_starts(&sha, 0);
  String prefix = "giftframe-fw:" + String(ver) + ":";
  mbedtls_sha256_update(&sha, (const unsigned char *)prefix.c_str(), prefix.length());

  static uint8_t buf[4096];
  WiFiClient *stream = http.getStreamPtr();
  size_t got = 0;
  uint32_t lastData = millis();
  bool writeOk = true;
  while (got < size && writeOk && millis() - lastData < 20000) {
    size_t avail = stream->available();
    if (!avail) { delay(5); continue; }
    size_t n = stream->readBytes(buf, min(avail, min(sizeof(buf), size - got)));
    if (!n) continue;
    mbedtls_sha256_update(&sha, buf, n);
    writeOk = Update.write(buf, n) == n;
    got += n;
    lastData = millis();
  }
  http.end();
  uint8_t hash[32];
  mbedtls_sha256_finish(&sha, hash);
  mbedtls_sha256_free(&sha);

  if (got != size || !writeOk) {
    Serial.println("ota: download incomplete");
    Update.abort();
    return false;
  }
  if (!otaSignatureOk(hash, sigHex)) {
    Serial.println("ota: BAD SIGNATURE, build rejected");
    Update.abort();
    return false;
  }
  if (!Update.end()) {
    Serial.printf("ota: install failed: %s\n", Update.errorString());
    return false;
  }
  Preferences pr;
  pr.begin("ota", false);
  pr.putInt("try", ver);
  pr.end();
  Serial.println("ota: installed, restarting");
  delay(200);
  ESP.restart();
  return true;
}

// call from loop() while Wi-Fi is up
void otaLoop() {
  if (otaNextMs && (int32_t)(millis() - otaNextMs) < 0) return;
  otaNextMs = millis() + OTA_RETRY_MS;
  if (!otaNextMs) otaNextMs = 1;

  HTTPClient http; WiFiClientSecure sec; WiFiClient plain;
  if (!httpBegin(http, sec, plain, gServer + "/api/firmware")) return;
  int code = http.GET();
  if (code != 200) { http.end(); return; }
  String body = http.getString();
  http.end();

  otaConfirm();                      // the server answered: this build works
  otaNextMs = millis() + OTA_CHECK_MS;
  if (!otaNextMs) otaNextMs = 1;

  int ver = jsonField(body, "version").toInt();
  size_t size = (size_t)jsonField(body, "size").toInt();
  String sig = jsonField(body, "sig");
  if (ver <= FW_VERSION || !size) return;

  Preferences pr;
  pr.begin("ota", true);
  int bad = pr.getInt("bad", 0);
  pr.end();
  if (ver == bad) return;            // this build already failed here once

  digitalWrite(LED_BUILTIN, LED_ON);
  otaInstall(ver, size, sig);        // restarts on success
}

#else

void otaBoot() {}
void otaLoop() {}

#endif
