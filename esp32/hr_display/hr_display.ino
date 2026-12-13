/*
  ESP32 lendo a frequencia cardiaca da Mi Band 6 pelo broadcast de FC (sem auth key).

  - Placa: qualquer ESP32 (testes de compilacao pensados para ESP32 DevKit / ESP32-S3)
  - Biblioteca: NimBLE-Arduino 1.4.x  (Gerenciador de Bibliotecas -> "NimBLE-Arduino" -> versao 1.4.x)
  - Saidas: Serial (115200), LED no pino LED_PIN pisca a cada leitura e fica aceso acima de HR_ALERT,
    e (opcional) POST para um webhook do Home Assistant via Wi-Fi.

  Antes: ative o compartilhamento/broadcast de FC no app oficial e deixe a FC continua ligada
  (ou um treino rodando) na pulseira.
*/
#include <NimBLEDevice.h>
#include <WiFi.h>
#include <HTTPClient.h>

// ---------- configuracao ----------
const char* NAME_HINT = "Band 6";      // parte do nome anunciado ("Mi Smart Band 6")
const int   LED_PIN   = 2;
const int   HR_ALERT  = 150;           // bpm
const char* WIFI_SSID = "";            // deixe vazio para nao usar Wi-Fi
const char* WIFI_PASS = "";
const char* WEBHOOK   = "http://homeassistant.local:8123/api/webhook/miband6_hr";
// ----------------------------------

static NimBLEUUID HR_SERVICE((uint16_t)0x180D);
static NimBLEUUID HR_MEAS((uint16_t)0x2A37);
static NimBLEAdvertisedDevice* target = nullptr;
static volatile int lastBpm = 0;
static volatile bool newReading = false;

class ScanCb : public NimBLEAdvertisedDeviceCallbacks {
  void onResult(NimBLEAdvertisedDevice* dev) override {
    bool nameMatch = dev->haveName() && String(dev->getName().c_str()).indexOf(NAME_HINT) >= 0;
    if (nameMatch || dev->isAdvertisingService(HR_SERVICE)) {
      Serial.printf("Encontrada: %s %s\n", dev->getName().c_str(), dev->getAddress().toString().c_str());
      NimBLEDevice::getScan()->stop();
      target = new NimBLEAdvertisedDevice(*dev);
    }
  }
};

void onHr(NimBLERemoteCharacteristic*, uint8_t* data, size_t len, bool) {
  if (len < 2) return;
  int bpm = (data[0] & 0x01) ? (data[1] | (data[2] << 8)) : data[1];
  lastBpm = bpm;
  newReading = true;
}

bool connectAndSubscribe() {
  NimBLEClient* c = NimBLEDevice::createClient();
  if (!c->connect(target)) { Serial.println("Falha ao conectar"); NimBLEDevice::deleteClient(c); return false; }
  NimBLERemoteService* s = c->getService(HR_SERVICE);
  NimBLERemoteCharacteristic* ch = s ? s->getCharacteristic(HR_MEAS) : nullptr;
  if (!ch || !ch->canNotify() || !ch->subscribe(true, onHr)) {
    Serial.println("Servico de FC indisponivel: o broadcast esta ligado?");
    c->disconnect();
    return false;
  }
  Serial.println("Recebendo FC...");
  return true;
}

void postWebhook(int bpm) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(WEBHOOK);
  http.addHeader("Content-Type", "application/json");
  http.POST(String("{\"bpm\":") + bpm + "}");
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  if (strlen(WIFI_SSID)) { WiFi.begin(WIFI_SSID, WIFI_PASS); }
  NimBLEDevice::init("");
  NimBLEScan* scan = NimBLEDevice::getScan();
  scan->setAdvertisedDeviceCallbacks(new ScanCb());
  scan->setActiveScan(true);
}

void loop() {
  static uint32_t lastPost = 0;
  if (!target) {
    NimBLEDevice::getScan()->start(5, false);
    delay(200);
    return;
  }
  static bool connected = false;
  if (!connected) {
    connected = connectAndSubscribe();
    if (!connected) { delete target; target = nullptr; delay(2000); return; }
  }
  if (newReading) {
    newReading = false;
    Serial.printf("FC %d bpm\n", lastBpm);
    digitalWrite(LED_PIN, HIGH);
    delay(lastBpm >= HR_ALERT ? 0 : 60);
    if (lastBpm < HR_ALERT) digitalWrite(LED_PIN, LOW);
    if (millis() - lastPost > 10000) { postWebhook(lastBpm); lastPost = millis(); }
  }
  // reconecta se cair
  if (connected && NimBLEDevice::getClientListSize() && !NimBLEDevice::getClientList()->front()->isConnected()) {
    Serial.println("Desconectou; procurando de novo");
    NimBLEDevice::deleteClient(NimBLEDevice::getClientList()->front());
    connected = false; delete target; target = nullptr;
  }
  delay(20);
}
