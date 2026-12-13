"""Testa a leitura de movimento contra duas gravacoes reais da Mi Band 6 (pulso esquerdo).

motion_sample.csv : parado, girar o antebraco p/ direita e esquerda, dobrar o pulso, mao p/ os lados,
                    3 flicks p/ direita, 3 p/ esquerda, chacoalhar.
motion_sample2.csv: parado, estalar o dedo, digitar/usar o mouse, mover o braco p/ os lados (devagar,
                    rapido, ir p/ direita e parar), levantar o antebraco, tomba-lo p/ os lados
                    (limpador de para-brisa), tombar p/ direita e segurar, abaixar.
motion_sample3.csv: chacoalhos curtos (play, pause, play, bem leve, com o braco levantado) e pegar um copo.
"""
import csv
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from miband6.motion import FS, ONE_G, MotionTracker, VolumeKnob  # noqa: E402

DATA = os.path.join(os.path.dirname(__file__), "data")


def load(name):
    with open(os.path.join(DATA, name)) as f:
        return [(r["fase"], int(r["x"]), int(r["y"]), int(r["z"])) for r in csv.DictReader(f)]


def replay(name, per_sample):
    tr = MotionTracker()
    for fase, x, y, z in load(name):
        ev = tr.feed(x, y, z)
        per_sample(fase, tr, ev)


def test_gestures():
    for name, expected in (
        ("motion_sample.csv", {"flick_dir": ["flick_right"] * 3, "flick_esq": ["flick_left"] * 3,
                               "chacoalha": ["shake"]}),
        ("motion_sample2.csv", {}),  # estalo de dedo, digitar, braco levantado/tombado: nenhum gesto
    ):
        got = defaultdict(list)
        replay(name, lambda fase, tr, ev: got[fase].extend(ev))
        got = {k: v for k, v in got.items() if v}
        assert got == expected, (name, got)
    print("gestos: 3 flicks p/ cada lado e 1 chacoalho; estalo de dedo, digitacao e braco levantado nao disparam")


def test_volume_by_pose():
    steps, active = defaultdict(list), defaultdict(int)
    knob = VolumeKnob()

    def each(fase, tr, ev):
        s = knob.step(tr.lean, tr.pitch, 1 / FS)
        if s:
            steps[fase].append(s)
        active[fase] += knob.active
    replay("motion_sample2.csv", each)
    for fase in ("parado", "estalo", "digita", "transl_lento", "transl_rapido", "so_direita"):
        assert not active[fase] and not steps[fase], (fase, active[fase], steps[fase])
    assert active["levanta"] > 50  # levantar o braco liga o modo volume...
    assert not steps["levanta"]  # ...sem mexer no volume enquanto nao tombar
    inc = steps["levanta_inclina"]
    assert inc.count(1) > 5 and inc.count(-1) > 5, inc  # tombar p/ os dois lados: sobe e desce
    assert steps["levanta_dir"] and set(steps["levanta_dir"]) == {1}  # tombado p/ direita: so sobe
    print(f"volume pelo braco: tombar p/ os lados deu +{inc.count(1)}/-{inc.count(-1)}, "
          f"tombado p/ direita +{len(steps['levanta_dir'])}; nada nas fases de uso normal")

    knob, descida = VolumeKnob(), []

    def lowering(fase, tr, ev):
        s = knob.step(tr.lean, tr.pitch, 1 / FS)
        if fase == "abaixa" and tr.pitch < 25 and s:
            descida.append(s)
    replay("motion_sample2.csv", lowering)
    assert not descida, descida  # abaixar o braco nao mexe no volume
    assert not knob.active


def test_shake_needs_real_shaking():
    """Um ou dois trancos fortes (levantar o braco rapido, bater a mao) nao sao chacoalho."""
    tr = MotionTracker()
    rest = (-700, 1600, 3800)
    got = []
    for i in range(int(FS * 6)):
        s = rest
        if i in (60, 63, 66):  # tres trancos fortes no mesmo sentido em ~0,25 s
            s = (-700, 1600 + 4 * ONE_G, 3800)
        got += tr.feed(*s)
    assert got == [], got
    # um chacoalho longo (5 s, como o da gravacao) da um unico evento
    one = []
    replay("motion_sample.csv", lambda fase, tr, ev: one.extend(e for e in ev if e == "shake"))
    assert one == ["shake"], one
    # gravacao 3: chacoalhos curtos do dia a dia (play, pause, play, bem leve, com o braco levantado)
    got = defaultdict(list)
    replay("motion_sample3.csv", lambda fase, tr, ev: got[fase].extend(ev))
    for fase in ("chac_1", "chac_2", "chac_3", "chac_curto", "chac_alto"):
        assert got[fase] == ["shake"], (fase, got[fase])
    for fase in ("parado", "pega_copo", "parado2"):
        assert not got[fase], (fase, got[fase])
    print("chacoalho: trancos isolados nao disparam; 5 s chacoalhando = 1 evento; "
          "5 de 5 chacoalhos curtos detectados (inclusive leve e com o braco levantado); pegar copo nao dispara")


if __name__ == "__main__":
    test_gestures()
    test_volume_by_pose()
    test_shake_needs_real_shaking()
