# miband6-kit

Kit em Python (+ um sketch ESP32) para usar a **Mi Band 6 como periférico BLE programável**: FC ao vivo, eventos, vibração, notificações, controle remoto do PC e ponte com Home Assistant, **sem depender do celular**.

A lógica de protocolo foi portada do [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge) (AGPL-3.0), incluindo a autenticação nova de 2021 (ECDH B-163 + sessão AES), que os projetos Python antigos não implementam.

## O que já foi verificado (e o que não foi)

| Parte | Como foi verificada |
| --- | --- |
| ECDH B-163 (`miband6/ecdh_b163.py`) | Bytes idênticos ao `ECDH_B163.java` original do Gadgetbridge e à biblioteca `cryptography` (curva SECT163R2) |
| Codificador chunked 2021 cifrado | Saída idêntica à classe Java `Huami2021ChunkedEncoder` em 24 combinações de MTU/tamanho/cifra |
| Fluxo completo (auth 2021 e clássica, notificação, música, eventos, vibração, bateria, relógio) | Contra uma pulseira simulada (`tests/test_client_mock.py`) |
| **Na Mi Band 6 real** (fw V1.0.6.20, hw V0.82.18.3, Windows 11, bleak 3.1) | Veja a tabela abaixo |

### Resultados numa Mi Band 6 real

| Comando | Resultado |
| --- | --- |
| `scan` | ✅ Anuncia "Mi Smart Band 6" com o serviço `FEE0`, **só quando o Bluetooth do celular está desligado** |
| `info` / auth | ✅ `auto` escolhe a auth 2021 e ela passa de primeira (`10 04 01` → `10 05 01`). O firmware vem da Software Revision `0x2A28` (não há `0x2A26`) |
| relógio | ✅ Acertado ao conectar via `0x2A2B` (dentro do `FEE0`); a pulseira aceita e lê de volta |
| `notify` | ✅ A pulseira confirma no `0x0020` com `10 00 80 01 01` e a mensagem entra na lista de notificações |
| `vibrate` | ⚠️ Escrita aceita em `0x2A06`, mas a unidade testada não vibrava nem com o próprio timer: não validado |
| `hr` | ✅ Leituras em `0x2A37` uns 15 s depois de ligar (a primeira tentativa às vezes vem vazia: espere o sensor achar o pulso) |
| `events` | ✅ Botões de música (`fe00`…`fe04`, `fee1`) e "Encontrar celular" (`08`/`0f`). O estado de música vai cifrado e a pulseira responde `…c3 01…` |
| `raw-probe --variant zepp` | ✅ **Stream bruto funciona**: acelerômetro, PPG e carimbos de tempo, ~25 Hz (seção 3) |
| `raw-probe --variant mb2` | ❌ A pulseira responde `10 02 04` ao `02` e não manda dados |
| Sketch ESP32 | Escrito para NimBLE-Arduino 1.4.x; **não compilado aqui** |

## 1. Preparação (uma vez)

1. **Pegue a auth key.** Pareie a pulseira com o Zepp Life uma vez e rode o [huami-token](https://codeberg.org/argrento/huami-token):
   ```bash
   git clone https://codeberg.org/argrento/huami-token && cd huami-token
   uv pip install -e .        # ou: pip install -e .
   huami-token --method amazfit --email SEU_EMAIL --password 'SUA_SENHA' --bt_keys
   ```
   Copie o `Key` (32 caracteres hex, sem o `0x`) do aparelho com `Active: Yes`. **Não desparee no app oficial**, isso invalida a chave.

   > ⚠️ **Omita `--password`** (ele pergunta a senha sem mostrar) e **não compartilhe a saída**: a versão 0.8.0 loga em DEBUG a requisição de login com a **senha em texto puro**, além dos tokens de acesso. Feche ou limpe o terminal depois (`Clear-History; Clear-Host` no PowerShell).
2. **Guarde a chave fora do código:**
   ```bash
   echo "0123456789abcdef0123456789abcdef" > ~/.miband6_key && chmod 600 ~/.miband6_key
   ```
   No Windows (PowerShell): `Set-Content -Path "$HOME\.miband6_key" -Value "SUA_CHAVE" -NoNewline -Encoding ascii`.
   (ou use `--key` ou a variável `MIBAND_AUTH_KEY`). Nunca faça commit dela.
3. **Instale as dependências** (Python 3.9+):
   ```bash
   pip install -r requirements.txt
   ```
4. **Libere a pulseira.** Só um aparelho controla a pulseira por vez: desligue o Bluetooth do celular, ou force a parada do Zepp Life/Gadgetbridge, antes de usar o kit no PC.

Funciona em Windows 10+, Linux (BlueZ) e macOS. No macOS o "endereço" é um UUID que o `scan` mostra.

## 2. Ferramentas

### `tools/mb6.py`: canivete
```bash
python tools/mb6.py scan                         # acha a pulseira e o endereço
python tools/mb6.py -v info                      # firmware, protocolo usado, bateria
python tools/mb6.py vibrate --pulses 3
python tools/mb6.py notify "CI" "Build quebrou na main"
python tools/mb6.py hr --seconds 300 --csv fc.csv
python tools/mb6.py events                       # mostra cada toque na tela de música, sono, etc.
python tools/mb6.py steps
python tools/mb6.py -v raw-probe --variant zepp  # EXPERIMENTAL: acelerômetro bruto
```
Se a auth automática falhar, force `--auth 2021` ou `--auth classic`.

Ao conectar, o kit acerta o relógio da pulseira com a hora do PC (como o Gadgetbridge faz), porque sem o celular ninguém mais acerta. Para não mexer no relógio, use `--no-time-sync` (ou `MiBand6(..., sync_time=False)` no código).

### `tools/remote.py`: a pulseira como controle do PC (sem celular)
```bash
python tools/remote.py slides     # próxima/anterior = setas; play = tela preta
python tools/remote.py media      # teclas de mídia e volume do sistema
python tools/remote.py macro --config macros.json
```
No modo **macro**, anterior/próxima escolhem um slot e o nome dele aparece na pulseira como "título da música". Play executa o slot (tecla, comando ou requisição HTTP) e a pulseira vibra para confirmar. Comece com `cp macros.example.json macros.json` e edite.

### `tools/tray.py`: ícone na bandeja do Windows
O mesmo controle remoto, mas como ícone na área "Mostrar ícones ocultos", sem janela de console:
```powershell
.\.venv\Scripts\pythonw.exe tools\tray.py
```
Botão direito no ícone: **Ligar/Desligar** (o clique esquerdo também alterna), **Modo** (Mídia, Mídia + gestos, Slides, Macros) e **Conectar ao abrir**.

No modo **Mídia + gestos** (também `python tools/remote.py gestos`) o acelerômetro fica ligado e, além dos botões da tela de música:
- **flick do pulso** (girar rápido e voltar) p/ direita = próxima, p/ esquerda = anterior; **chacoalhar** = play/pause;
- **volume pelo braço, sem clicar**: levante o antebraço (mão p/ cima) e tombe-o p/ a direita (sobe) ou p/ a esquerda (desce), como limpador de para-brisa; abaixe para sair.

Calibrado com duas gravações reais (pulseira no pulso esquerdo) em `tests/data/`: estalar o dedo, digitar e levantar o braço não disparam gestos. A pulseira desliga o stream sozinha a cada ~72 s; o kit religa na hora (fica <1 s sem dados). Gasta mais bateria da pulseira. Cores: cinza = desligado, laranja = procurando, verde = conectado. Enquanto está ligado, a pulseira não fala com o celular: use **Desligar** para devolvê-la. Lembra o último modo em `~/.miband6_tray.json` e grava o log em `~/miband6_tray.log`. Para abrir com o Windows, ponha um atalho para o comando acima em `shell:startup`.

### `tools/mqtt_bridge.py`: Home Assistant
```bash
python tools/mqtt_bridge.py --broker 192.168.0.10 --user ha --password '...'
```
Cria sozinho no HA os sensores de FC e bateria e um gatilho de dispositivo para os eventos. Para mandar coisas para a pulseira, publique em `miband6/notify` (`{"title":"Porta","body":"Campainha"}`) ou em `miband6/vibrate` (`3`). Exemplos em `examples/home_assistant.yaml`.

### `tools/hr_broadcast.py`: FC sem auth key
Ligue o compartilhamento de FC no app oficial e rode `python tools/hr_broadcast.py --csv fc.csv`.

### `tools/slide_server.py`: caminho via celular
Para quem prefere manter a pulseira no Gadgetbridge/Notify: o Tasker chama `http://IP_DO_PC:8765/key/right?token=SEGREDO`.
```bash
python tools/slide_server.py --token SEGREDO
```

### `esp32/hr_display/`
O ESP32 lê o broadcast de FC, pisca um LED a cada batimento, mantém o LED aceso acima de um limite e pode postar em um webhook do HA.

## 3. Experimento: acelerômetro bruto

Os UUIDs 0x0001/0x0002 (controle e dados de sensor bruto) existem no protocolo Huami desde a Mi Band 2. O Gadgetbridge usa esta sequência para ligar o stream nas pulseiras Zepp OS: `01 03 19` → `01 03 00 00 00 19` → `02` (parar: `03`).

**Na Mi Band 6 (fw V1.0.6.20) a variante `zepp` funciona.** A pulseira responde `10 01 03 02` e `10 01 01 02` aos dois primeiros comandos e, depois do `02`, manda na 0x0002 três tipos de pacote intercalados:

| Tipo | Conteúdo (`parse_raw_sensor`) | Observado |
| --- | --- | --- |
| `00` `accel` | x, y, z int16 LE, 10–11 amostras por pacote | parado, o módulo dá ~4160 (≈ 1 g na escala ±4100) |
| `01` `ppg` (provável) | uint16 LE, 16 amostras por pacote | o nível salta (~0x4E.. → ~0x9D..), como um ajuste de ganho do LED |
| `07` `timestamp` | índice, sensor (`accel`/`ppg`), uint32 LE em ms | ~400 ms por pacote de accel e ~648 ms por pacote de PPG, ou seja, ~25 Hz (`0x19` no comando) |

A variante `mb2` (`01 01 19` → `02`) é recusada (`10 02 04`). Com o accel você já tem dados para reconhecer gestos; o tipo `01` ainda precisa ser confirmado como PPG.

## 4. Problemas comuns

| Sintoma | Causa provável |
| --- | --- |
| `Pulseira não encontrada` / `scan` vazio | Ela ainda está conectada ao celular (desligue o Bluetooth dele), ou o Bluetooth do PC está desligado |
| Notificação não aparece na tela nem vibra, mas está na lista | A pulseira está em "não perturbe"/modo sono ou com a vibração desligada. Teste com o timer da própria pulseira: se ele não vibrar, não é o kit |
| Relógio da pulseira errado | Sem o celular ninguém acerta a hora; o kit acerta ao conectar (a menos que use `--no-time-sync`) |
| `hr` sem leituras | O sensor leva ~15 s para começar; aperte a pulseira no pulso e rode de novo |
| `auth ... recusada` | Chave errada, ou a pulseira foi despareada no app oficial depois de você extrair a chave |
| Conecta mas os botões de música não geram eventos | A tela de música só responde se houver "faixa tocando": o `events`/`remote` envia isso. Feche e abra a tela de música na pulseira |
| A pulseira mostra "atualize o app" | Ela espera o protocolo 2021: use `--auth 2021` |
| Linux: erro de permissão | Rode com um usuário no grupo `bluetooth` ou dê `setcap` ao Python |

## Licença

AGPL-3.0, por ser trabalho derivado do Gadgetbridge. Projeto não oficial, sem relação com Xiaomi ou Huami. Use por sua conta e risco.
