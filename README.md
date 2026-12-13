# miband6-kit

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Plataformas](https://img.shields.io/badge/plataformas-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg)
![Testado na Mi Band 6 real](https://img.shields.io/badge/testado-Mi%20Band%206%20real-brightgreen.svg)

Use a **Mi Band 6 como controle e sensor do seu computador, sem precisar do celular.**

Esta é uma biblioteca Python com ferramentas prontas, construída sobre BLE ([bleak](https://github.com/hbldh/bleak)). Ela implementa a **autenticação Huami de 2021**, com ECDH B-163 e sessão AES. A maioria dos projetos Python antigos não implementa essa autenticação, e por isso não conecta nos firmwares atuais.

- 📳 **Vibração sob demanda**, com pulsos e duração escolhidos.
- 🎵 **Controle de mídia:** os botões da tela de música controlam o PC, e a pulseira mostra o nome da faixa que está tocando.
- 🤚 **Gestos com o pulso**, pelo acelerômetro bruto:
  - flick para trocar de faixa;
  - chacoalhar para play/pause;
  - **volume pelo braço**, sem clicar em nada.
- 🖥️ **Ícone na bandeja do Windows:** liga, desliga e troca de modo com um clique.
- ❤️ **Frequência cardíaca ao vivo**, eventos, notificações, bateria e relógio.
- 🏠 **Ponte MQTT para o Home Assistant**, com descoberta automática.
- 🧪 Protocolo verificado byte a byte contra o Gadgetbridge, e gestos calibrados com gravações reais.

> Projeto não oficial, sem relação com Xiaomi, Huami ou Zepp. Use por sua conta e risco.

---

## Sumário

- [Compatibilidade e status](#compatibilidade-e-status)
- [Instalação](#instalação)
- [Início rápido](#início-rápido)
- [Ferramentas](#ferramentas)
- [Gestos e volume pelo braço](#gestos-e-volume-pelo-braço)
- [Usando como biblioteca](#usando-como-biblioteca)
- [Notas de protocolo](#notas-de-protocolo)
- [Testes](#testes)
- [Solução de problemas](#solução-de-problemas)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Contribuindo](#contribuindo)
- [Créditos e licença](#créditos-e-licença)

---

## Compatibilidade e status

Testado numa **Mi Band 6 real** com:
- firmware V1.0.6.20 e hardware V0.82.18.3;
- Windows 11, Python 3.12 e bleak 3.1.

| Recurso | Status | Observações |
| --- | :---: | --- |
| Scan e conexão | ✅ | A pulseira só anuncia quando **não** está conectada ao celular |
| Autenticação 2021 (ECDH + AES) | ✅ | Escolhida automaticamente. A autenticação clássica continua disponível |
| Acertar o relógio | ✅ | Feito automaticamente ao conectar, pela característica `0x2A2B` |
| Notificações | ⚠️ | Confirmadas pela pulseira e listadas nela, mas na unidade testada não aparecem na tela nem vibram |
| Frequência cardíaca | ✅ | Leituras começam em cerca de 15 s |
| Botões da tela de música | ✅ | Play, pause, próxima, anterior e volume |
| Nome da faixa na pulseira | ✅ | Vem do Windows Media Controls |
| Acelerômetro bruto (~26 Hz) | ✅ | Usado pelos gestos. A pulseira para o stream a cada ~72 s, e o kit religa sozinho |
| Gestos (flick, chacoalho, volume pelo braço) | ✅ | Calibrados com o pulso esquerdo |
| Vibração | ✅ | Pelo comando de padrão de vibração do Huami. O Alert Level `0x2A06` não vibra na Mi Band 6 |
| Sketch ESP32 | ⚠️ | Escrito para NimBLE-Arduino 1.4.x, mas ainda não compilado |

Funciona em Windows 10+, Linux (BlueZ) e macOS. No macOS, o "endereço" da pulseira é um UUID, que o comando `scan` mostra.

---

## Instalação

```bash
git clone https://github.com/Reuel737/miband6-kit.git
cd miband6-kit
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

As dependências obrigatórias são só `bleak` e `pycryptodome`. As outras são opcionais:

| Dependência | Usada por |
| --- | --- |
| `pynput` | Teclas e mídia no PC |
| `paho-mqtt` | Ponte com o Home Assistant |
| `pystray` e `pillow` | Ícone na bandeja |
| `winrt-Windows.Media.Control` | Nome da faixa tocando, só no Windows |

### Obtendo a auth key

A pulseira exige uma chave de 16 bytes, que é criada quando ela é pareada com o app oficial.

1. Pareie a pulseira uma vez com o **Zepp Life**.
2. Extraia a chave com o [huami-token](https://codeberg.org/argrento/huami-token):
   ```bash
   huami-token --method amazfit --email SEU_EMAIL --bt_keys
   ```
   Copie o campo `Key` (32 caracteres hex, sem `0x`) do aparelho marcado com `Active: Yes`.
3. Guarde a chave **fora do repositório**:
   ```bash
   # Linux/macOS
   echo "SUA_CHAVE" > ~/.miband6_key && chmod 600 ~/.miband6_key
   ```
   ```powershell
   # Windows
   Set-Content -Path "$HOME\.miband6_key" -Value "SUA_CHAVE" -NoNewline -Encoding ascii
   ```
   Você também pode passar a chave com `--key` ou pela variável `MIBAND_AUTH_KEY`.

> [!WARNING]
> - **Não passe `--password` na linha de comando.** Sem ele, o huami-token pede a senha sem mostrá-la na tela.
> - **Não compartilhe a saída do huami-token.** A versão 0.8.0 registra em DEBUG a requisição de login com a **senha em texto puro**, junto com os tokens de acesso. Limpe o terminal depois.
> - **Não desparee a pulseira no app oficial**, porque isso invalida a chave.

---

## Início rápido

Desligue o Bluetooth do celular (só um aparelho controla a pulseira por vez) e rode:

```bash
python tools/mb6.py scan          # acha a pulseira
python tools/mb6.py -v info       # firmware, autenticação usada, bateria
python tools/mb6.py notify "CI" "Build quebrou na main"
python tools/mb6.py hr --seconds 60
```

No Windows, para usar no dia a dia:

```powershell
.\.venv\Scripts\pythonw.exe tools\tray.py
```

O comando acima abre o ícone da bandeja. Com ele ligado, abra a **tela de música** na pulseira.

---

## Ferramentas

### `tools/mb6.py`: linha de comando

```bash
python tools/mb6.py scan
python tools/mb6.py -v info
python tools/mb6.py vibrate --pulses 3
python tools/mb6.py notify "Título" "Mensagem"
python tools/mb6.py hr --seconds 300 --csv fc.csv
python tools/mb6.py events                       # mostra cada toque na tela de música
python tools/mb6.py steps
python tools/mb6.py -v raw-probe --variant zepp  # stream bruto do acelerômetro
```

Opções globais:

| Opção | Efeito |
| --- | --- |
| `--auth auto`, `--auth 2021` ou `--auth classic` | Escolhe a autenticação |
| `--address` | Conecta num endereço específico |
| `--key` | Passa a auth key |
| `--no-time-sync` | Não acerta o relógio da pulseira |

### `tools/tray.py`: ícone na bandeja do Windows

O controle remoto fica na área de ícones ocultos, sem janela de console.

- **Clique esquerdo:** liga ou desliga.
- **Clique direito:**
  - **Modo:** Mídia, Mídia + gestos, Slides ou Macros;
  - **Conectar ao abrir**;
  - **Abrir log**.
- **Cor do ícone:** cinza = desligado, laranja = procurando, verde = conectado.

O app lembra o último modo em `~/.miband6_tray.json` e grava o log em `~/miband6_tray.log`. Para abrir com o Windows, crie um atalho para o comando em `shell:startup`.

Enquanto o app está ligado, a pulseira não fala com o celular. Use **Desligar** para devolvê-la ao celular.

### `tools/remote.py`: a pulseira como controle remoto

```bash
python tools/remote.py media      # teclas de mídia e volume; nome da faixa na pulseira
python tools/remote.py gestos     # mídia + gestos do pulso (veja abaixo)
python tools/remote.py slides     # anterior/próxima = setas; play = tela preta
python tools/remote.py macro --config macros.json
```

No modo **macro**:
- anterior e próxima escolhem um slot, e o nome do slot aparece na pulseira como título da música;
- play executa o slot, que pode ser uma tecla, um comando ou uma requisição HTTP.

Comece copiando `macros.example.json` para `macros.json`.

### `tools/mqtt_bridge.py`: Home Assistant

```bash
python tools/mqtt_bridge.py --broker 192.168.0.10 --user ha --password '...'
```

A ponte cria sozinha, no Home Assistant, os sensores de frequência cardíaca e bateria e um gatilho de dispositivo para os botões. Para falar com a pulseira, publique:
- em `miband6/notify`, com `{"title": "Porta", "body": "Campainha"}`;
- ou em `miband6/vibrate`, com `3`.

Há exemplos em [`examples/home_assistant.yaml`](examples/home_assistant.yaml).

### Outras

| Ferramenta | Para quê |
| --- | --- |
| `tools/hr_broadcast.py` | Lê a frequência cardíaca **sem auth key**, pelo broadcast que o app oficial permite ligar |
| `tools/slide_server.py` | Servidor HTTP para quem mantém a pulseira no celular: Tasker ou Gadgetbridge chamam `/key/right?token=...` |
| `esp32/hr_display/` | Um ESP32 lê o broadcast de frequência cardíaca, pisca um LED a cada batimento e pode chamar um webhook |

---

## Gestos e volume pelo braço

No modo **Mídia + gestos**, o kit liga o acelerômetro bruto da pulseira e reconhece estes movimentos:

| Movimento | Ação |
| --- | --- |
| **Flick** do pulso para a direita (girar rápido e voltar) | Próxima faixa |
| **Flick** para a esquerda | Faixa anterior |
| **Chacoalhar** a mão | Play/pause |
| **Levantar o antebraço** (mão para cima) e **tombá-lo** para a direita ou para a esquerda, como um limpador de para-brisa | Sobe ou desce o volume. Quanto mais tombado, mais rápido. Abaixe o braço para sair |

**Como a detecção foi calibrada:** o detector ([`miband6/motion.py`](miband6/motion.py)) usa só o acelerômetro, porque a Mi Band 6 não expõe giroscópio. Ele foi calibrado com três gravações reais, feitas com a pulseira no pulso esquerdo, que estão em [`tests/data/`](tests/data):
- **estalar os dedos, digitar, usar o mouse, levantar o braço e pegar um copo não disparam gestos**;
- cada chacoalho gera um único evento, mesmo os leves ou feitos com o braço levantado;
- enquanto o volume pelo braço está ativo, os flicks ficam desligados, para não confundir os dois.

**Bateria:** o stream bruto gasta mais bateria da pulseira do que o modo **Mídia**.

---

## Usando como biblioteca

```python
import asyncio
from miband6 import MiBand6, find_band, load_key

async def main():
    dev = await find_band()                      # ou find_band(address="AA:BB:...")
    band = MiBand6(dev, load_key(), on_event=lambda ev: print("evento:", ev))
    await band.connect()                         # autentica e acerta o relógio
    try:
        print(await band.info())
        await band.notify("Olá", "Vindo do Python")
        await band.vibrate(pulses=2)                 # ou band.vibrate_raw([800, 200, 300])
        await band.set_music(True, track="Minha faixa", artist="Artista")
        await band.start_heart_rate(lambda bpm: print("FC:", bpm))
        await asyncio.sleep(30)
        await band.stop_heart_rate()
    finally:
        await band.disconnect()

asyncio.run(main())
```

Para gestos, alimente um `MotionTracker` com as amostras do acelerômetro:

```python
from miband6.motion import MotionTracker

tracker = MotionTracker()

def on_raw(pkt):
    if pkt["type"] == "accel":
        for x, y, z in pkt["samples"]:
            for gesture in tracker.feed(x, y, z):    # "flick_right", "flick_left", "shake"
                print(gesture)

await band.probe_raw_sensor(on_raw, variant="zepp", keep_alive=True)
```

Principais métodos de `MiBand6`:
- `connect` e `disconnect`;
- `info` e `battery`;
- `notify`;
- `vibrate`, `vibrate_raw` e `set_vibration_pattern`;
- `set_music`;
- `set_time` e `get_time`;
- `start_heart_rate` e `stop_heart_rate`;
- `realtime_steps`;
- `probe_raw_sensor` e `stop_raw_sensor`.

---

## Notas de protocolo

Esta seção registra o que foi observado na Mi Band 6 com firmware V1.0.6.20. Pode ser útil para outros projetos.

<details>
<summary><b>Autenticação e canais</b></summary>

- **Autenticação 2021:** ECDH na curva B-163 (sect163r2), seguido de uma chave de sessão AES. Ela trafega pelo canal *chunked* `0x0016`/`0x0017`, no endpoint `0x0082`. A sequência bem-sucedida é `10 04 01` e depois `10 05 01`.
- **Notificações:** vão pelo canal chunked antigo `0x0020`, tipo 0, sem cifra. A pulseira confirma com `10 00 80 01 01 00 00`.
- **Estado de música:** vai cifrado pelo endpoint `0x0090`.
- **Firmware:** não existe a característica `0x2A26`. A versão vem da Software Revision `0x2A28`.
</details>

<details>
<summary><b>Relógio (<code>0x2A2B</code>, dentro do serviço <code>FEE0</code>)</b></summary>

São 11 bytes, nesta ordem:
- ano (LE);
- mês, dia, hora, minuto, segundo;
- dia da semana (1 = segunda);
- fração;
- ajuste;
- fuso em quartos de hora (int8).

Sem o celular, ninguém mais acerta o relógio da pulseira, por isso o kit faz isso ao conectar.
</details>

<details>
<summary><b>Eventos (<code>0x0010</code>)</b></summary>

| Bytes | Evento |
| --- | --- |
| `fe00` / `fe01` | play / pause |
| `fe03` / `fe04` | próxima / anterior |
| `fe05` / `fe06` | volume + / − |
| `fee1` | tela de música fechada |
| `08` / `0f` | encontrar celular |

Segurar um botão não gera nenhum evento extra, então não há como fazer "segurar para repetir".
</details>

<details>
<summary><b>Vibração</b></summary>

- O Immediate Alert (`0x2A06`), usado por pulseiras mais antigas, **não vibra** na Mi Band 6. Escrever com confirmação devolve `Request Not Supported`.
- O que vibra é o **"testar padrão"**, enviado pelo canal chunked tipo 2: `20 <tipo> <pares | 0x40 | 0x80> <ligado, desligado em ms, uint16 LE>…`.
  - Com o bit `0x80`, a pulseira vibra na hora e não grava nada.
  - Sem o bit `0x80`, ela grava o padrão daquele tipo de alerta.
- Tipos: `00` app, `01` chamada, `02` SMS, `04` meta, `05` alarme, `06` inatividade, `08` lembrete, `09` achar a pulseira.
</details>

<details>
<summary><b>Sensor bruto (<code>0x0001</code> controle, <code>0x0002</code> dados)</b></summary>

- **Ligar:** `01 03 19`, depois `01 03 00 00 00 19`, depois `02`. A pulseira responde `10 01 03 02` e `10 01 01 02`. **Parar:** `03`.
- **Pacotes na `0x0002`:**

| Tipo | Conteúdo | Observado |
| --- | --- | --- |
| `00` accel | x, y, z em int16 LE, ~10 amostras por pacote | 1 g ≈ 4100, cerca de 26 Hz |
| `01` PPG (provável) | uint16 LE, 16 amostras por pacote | Saltos de nível, como um ajuste de ganho do LED |
| `07` timestamp | índice, sensor, uint32 LE em ms | — |

- **Fim do stream:** a pulseira encerra o stream sozinha cerca de **72 s** depois de ligado e manda `10 02 07`.
  - Reenviar só o `02` derruba o stream, e a resposta é `10 02 04`.
  - Religar a sequência completa depois do `10 02 07` funciona. É o que o `keep_alive=True` faz.
- **Variante da Mi Band 2:** `01 01 19` seguido de `02` é recusada com `10 02 04`.
</details>

---

## Testes

```bash
python tests/test_ecdh.py          # ECDH B-163 contra a biblioteca cryptography (pip install cryptography)
python tests/test_client_mock.py   # fluxo completo contra uma pulseira simulada
python tests/test_motion.py        # gestos e volume contra as gravações reais
```

`tests/cross_check_java_*.py` comparam a saída com as classes Java originais do Gadgetbridge. Para isso, elas precisam do Gadgetbridge compilado localmente.

---

## Solução de problemas

| Sintoma | Causa provável |
| --- | --- |
| `scan` vazio ou "pulseira não encontrada" | A pulseira ainda está conectada ao celular (desligue o Bluetooth dele), ou o Bluetooth do PC está desligado |
| `auth ... recusada` | A chave está errada, ou a pulseira foi despareada no app oficial depois que você extraiu a chave |
| A pulseira pede "atualize o app" | Ela espera a autenticação 2021. Use `--auth 2021` |
| A notificação entra na lista mas não aparece nem vibra | A pulseira está em "não perturbe" ou modo sono, ou com a vibração desligada. Teste com o timer da própria pulseira |
| `hr` não mostra leituras | O sensor leva cerca de 15 s para começar. Ajuste a pulseira no pulso e rode de novo |
| Os botões de música não fazem nada | Feche e abra a tela de música na pulseira com o kit conectado |
| Os gestos param depois de ~1 min | A pulseira encerra o stream a cada 72 s. Confira no log se aparece "religando" |
| Gestos disparando sem querer | Os gestos foram calibrados no pulso esquerdo. Ajuste os limites de `MotionTracker` ou abra uma issue com uma gravação |
| Erro de permissão no Linux | Use um usuário do grupo `bluetooth` ou dê `setcap` ao Python |

---

## Estrutura do projeto

```text
miband6/
  client.py        cliente BLE assíncrono (MiBand6, find_band, load_key)
  protocol.py      UUIDs, codificadores e parsers
  ecdh_b163.py     ECDH na curva B-163 em Python puro
  motion.py        detector de gestos e volume pelo braço
tools/             mb6 (CLI), remote, tray, mqtt_bridge, hr_broadcast, slide_server
tests/             testes e gravações reais do acelerômetro (tests/data)
examples/          configuração de exemplo do Home Assistant
esp32/             sketch do ESP32 para o broadcast de frequência cardíaca
assets/            ícone da bandeja
```

---

## Contribuindo

Issues e pull requests são bem-vindos, principalmente:
- resultados em **outros firmwares** ou na **Mi Band 6 NFC**;
- gravações de gestos com a pulseira no **pulso direito**. Anexe um CSV com as amostras `x,y,z` do acelerômetro, no formato de `tests/data/`;
- confirmação do formato do pacote PPG (tipo `01`);
- uma pista de por que as notificações entram na lista mas não aparecem na tela nem vibram.

Antes de abrir um PR, rode os três testes da seção [Testes](#testes). **Nunca** inclua a sua auth key ou a saída do huami-token.

---

## Créditos e licença

- A lógica do protocolo foi portada do [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge) (AGPL-3.0), incluindo a autenticação 2021 e o codificador chunked.
- A extração da chave usa o [huami-token](https://codeberg.org/argrento/huami-token).
- A comunicação BLE é feita pelo [bleak](https://github.com/hbldh/bleak).

Por ser trabalho derivado do Gadgetbridge, este projeto é distribuído sob a **[GNU AGPL-3.0](LICENSE)**.
