"""Leitura de movimento a partir do acelerometro bruto da Mi Band 6 (stream da variante zepp, ~26 Hz).

Calibrado com uma gravacao real (tests/data/motion_sample.csv), pulseira no pulso esquerdo, tela para cima:
  - girar o antebraco (como maçaneta) muda o "roll" = atan2(y, z): direita -> negativo, esquerda -> positivo
  - dobrar o pulso (mao para cima/baixo) muda o "pitch" = atan2(-x, hypot(y, z))
  - um giro lento passa no maximo de ~55 graus a cada 140 ms; um flick passa de 70
  - chacoalhar satura o sensor (|a| > 30000); o flick mais forte ficou em ~8000

Sem dependencias: tudo em Python puro, para dar para testar com dados gravados.
"""
import math
from collections import deque
from typing import List

ONE_G = 4100  # contagens por 1 g (modulo em repouso ~4160)
FS = 26.0  # amostras por segundo, aproximado


def _wrap(deg: float) -> float:
    """Diferenca angular normalizada para (-180, 180]."""
    while deg > 180:
        deg -= 360
    while deg <= -180:
        deg += 360
    return deg


class MotionTracker:
    """Alimente com feed(x, y, z) a cada amostra; devolve os gestos detectados naquela amostra.

    Gestos: "flick_right", "flick_left" (giro rapido do pulso e volta) e "shake" (chacoalhar).
    Os angulos suavizados ficam em .roll, .pitch e .lean (graus), para o volume pelo braco.

    Rejeicoes calibradas na segunda gravacao (tests/data/motion_sample2.csv):
      - estalar o dedo da um tranco de ~4,4 g (o flick mais forte ~2 g): tranco > jolt_g anula o flick
      - com o antebraco levantado (pitch > raised_deg) nao ha flicks: essa pose e a do volume
      - chacoalho (tests/data/motion_sample3.csv): rajada curta, ~0,5 s, ~10 picos acima de 2 g; o
        vaivem aparece num eixo (y: +, -, +) intercalado com picos de outro (z). Exige `shake_peaks`
        picos acima de `shake_g` em 1 s, com `shake_flips` inversoes de sentido dentro de um mesmo
        eixo; um evento por chacoalho. Trancos isolados (levantar o braco, estalo) nao passam.
    """

    def __init__(self, fs: float = FS, smooth: float = 0.25, flick_rate: float = 70.0, flick_deg: float = 35.0,
                 shake_g: float = 2.5, shake_peaks: int = 4, shake_flips: int = 2, jolt_g: float = 2.6,
                 raised_deg: float = 30.0):
        self.fs = fs
        self.smooth = smooth  # filtro passa-baixa da gravidade (0..1; maior = mais rapido)
        self.flick_rate = flick_rate  # graus em ~140 ms para contar como flick
        self.flick_deg = flick_deg  # quanto o pulso precisa sair da posicao de base
        self.shake_level = shake_g * ONE_G
        self.shake_peaks = shake_peaks
        self.shake_flips = shake_flips
        self.jolt_level = jolt_g * ONE_G
        self.raised_deg = raised_deg
        self._g_slow = None  # gravidade bem lenta, para achar o sentido de cada pico do chacoalho
        self.n = 0
        self.g = None  # gravidade suavizada (x, y, z)
        self._hist = deque(maxlen=5)  # roll instantaneo das ultimas ~150 ms
        self._base = None  # posicao de repouso do roll (lenta)
        self._quiet_until = 0.0  # sem novos flicks ate este instante (s)
        self._excursion = False
        self._pending = None  # (gesto, instante): flick aguardando confirmar que nao e chacoalho
        self._shakes = deque()  # (instante, eixo, sentido) dos picos fortes do ultimo 1 s
        self._shake_armed = True
        self._last_peak = -10.0
        self._last_shake = -10.0

    @property
    def t(self) -> float:
        return self.n / self.fs

    @property
    def roll(self) -> float:
        gx, gy, gz = self.g
        return math.degrees(math.atan2(gy, gz))

    @property
    def pitch(self) -> float:
        gx, gy, gz = self.g
        return math.degrees(math.atan2(-gx, math.hypot(gy, gz)))

    @property
    def lean(self) -> float:
        """Quanto a gravidade cai no eixo y da pulseira (graus, -90..90). Com o antebraco em pe,
        e o 'limpador de para-brisa': tombar p/ a direita diminui, p/ a esquerda aumenta."""
        gx, gy, gz = self.g
        norm = math.sqrt(gx * gx + gy * gy + gz * gz) or 1.0
        return math.degrees(math.asin(max(-1.0, min(1.0, gy / norm))))

    def feed(self, x: int, y: int, z: int) -> List[str]:
        self.n += 1
        t = self.t
        if self.g is None:
            self.g = (x, y, z)
        a = self.smooth
        self.g = tuple(g + a * (v - g) for g, v in zip(self.g, (x, y, z)))
        if self._g_slow is None:
            self._g_slow = (x, y, z)
        self._g_slow = tuple(g + 0.04 * (v - g) for g, v in zip(self._g_slow, (x, y, z)))

        # angulos sempre comparados pelo caminho mais curto: num flick forte a aceleracao inverte o z
        # por um instante e o atan2 cruza +-180; "desenrolar" isso inventaria voltas inteiras
        inst = math.degrees(math.atan2(y, z))
        self._hist.append(inst)
        if self._base is None:
            self._base = inst
        if t < 1.0:  # primeiro segundo: o filtro ainda esta se ajustando (e o 1o pacote pode vir torto)
            self._base = inst
            return []

        events = []
        mag = math.sqrt(x * x + y * y + z * z)
        if mag > self.jolt_level:  # tranco (estalo de dedo, batida): nada perto disso vira flick
            self._pending = None
            self._quiet_until = max(self._quiet_until, t + 0.8)
        if self.pitch > self.raised_deg:  # antebraco levantado = pose do volume: sem flicks
            self._pending = None
            self._quiet_until = max(self._quiet_until, t + 0.5)
        # chacoalhar: muitos picos fortes em 1 s, indo e voltando; um evento por chacoalho
        if mag > self.shake_level:
            self._last_peak = t
            self._pending = None  # o "flick" era o comeco de um chacoalho
            dyn = [v - g for v, g in zip((x, y, z), self._g_slow)]
            axis = max(range(3), key=lambda i: abs(dyn[i]))
            self._shakes.append((t, axis, dyn[axis] > 0))
            while self._shakes and t - self._shakes[0][0] > 1.0:
                self._shakes.popleft()
            self._quiet_until = max(self._quiet_until, t + 0.8)
            flips = 0
            for ax in range(3):  # inversoes de sentido dentro de cada eixo (picos de outro eixo no meio nao atrapalham)
                signs = [sg for _, a, sg in self._shakes if a == ax]
                flips = max(flips, sum(1 for a, b in zip(signs, signs[1:]) if a != b))
            if self._shake_armed and len(self._shakes) >= self.shake_peaks and flips >= self.shake_flips \
                    and t - self._last_shake >= 2.0:
                events.append("shake")
                self._shake_armed = False
                self._last_shake = t
        elif not self._shake_armed and t - self._last_peak > 1.5:
            self._shake_armed = True  # parou de chacoalhar ha 1,5 s: aceita um novo

        if self._pending and t - self._pending[1] >= 0.25:
            events.append(self._pending[0])
            self._pending = None

        dev = _wrap(inst - self._base)
        rate = _wrap(self._hist[-1] - self._hist[0])
        if self._excursion:
            # espera o pulso voltar perto da base (ou 1 s) antes de aceitar outro flick
            if abs(dev) < 20 or t > self._quiet_until + 0.5:
                self._excursion = False
        elif t >= self._quiet_until and abs(rate) > self.flick_rate and abs(dev) > self.flick_deg \
                and (rate > 0) == (dev > 0):
            self._pending = ("flick_right" if dev < 0 else "flick_left", t)
            self._excursion = True
            self._quiet_until = t + 0.5

        if not self._excursion:  # a base acompanha devagar a postura (giros lentos, mudar de posicao)
            self._base = _wrap(self._base + 0.03 * _wrap(inst - self._base))
        return events


class VolumeKnob:
    """Volume pelo braco, sem clicar em nada.

    Levante o antebraco (pitch > raise_on por hold_on s): o "tombo" lateral naquele instante vira o
    centro. Tombe o antebraco p/ a direita (como limpador de para-brisa) para subir e p/ a esquerda
    para descer; quanto mais tombado, mais rapido. Abaixe o braco para sair.

    Calibrado em tests/data/motion_sample2.csv (pulseira no pulso esquerdo):
      - tombar p/ a direita derruba o pitch (de ~68 ate ~0 graus) e muda o lean ~-22 graus; p/ a
        esquerda o pitch fica alto e o lean muda ~+37. Por isso a direita conta `right_boost` vezes
        e pitch baixo so conta como "abaixou" se o braco nao estiver tombado p/ a direita.

    step(lean, pitch, dt) devolve +1 (subir um degrau), -1 (descer) ou 0.
    """

    def __init__(self, dead: float = 8.0, full: float = 30.0, max_rate: float = 12.0, right_boost: float = 1.5,
                 raise_on: float = 35.0, raise_off: float = 25.0, hold_on: float = 0.5, hold_off: float = 0.4):
        self.dead, self.full, self.max_rate, self.right_boost = dead, full, max_rate, right_boost
        self.raise_on, self.raise_off, self.hold_on, self.hold_off = raise_on, raise_off, hold_on, hold_off
        self.ref = None
        self.active = False
        self._acc = 0.0
        self._t_on = 0.0
        self._t_off = 0.0

    def reset(self):
        self.active, self.ref, self._acc, self._t_on, self._t_off = False, None, 0.0, 0.0, 0.0

    def step(self, lean: float, pitch: float, dt: float) -> int:
        if not self.active:
            self._t_on = self._t_on + dt if pitch > self.raise_on else 0.0
            if self._t_on >= self.hold_on:
                self.active, self.ref, self._acc, self._t_off = True, lean, 0.0, 0.0
            return 0
        off = self.ref - lean  # tombar p/ direita (lean menor) = positivo = subir
        if off > 0:
            off *= self.right_boost
        if pitch < self.raise_off and off <= self.dead:
            # braco baixo e nao tombado p/ a direita: esta abaixando; nada de volume, so sair
            self._acc = 0.0
            self._t_off += dt
            if self._t_off >= self.hold_off:
                self.reset()
            return 0
        self._t_off = 0.0
        mag = abs(off)
        if mag <= self.dead:
            self._acc = 0.0
            return 0
        frac = min(1.0, (mag - self.dead) / (self.full - self.dead))
        self._acc += dt * self.max_rate * (0.15 + 0.85 * frac * frac)  # degraus por segundo
        if self._acc >= 1.0:
            self._acc -= 1.0
            return 1 if off > 0 else -1
        return 0
