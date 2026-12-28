import pytest

from cerebro.voz.leitura import extenso, frases
from cerebro.voz.texto_ouvido import tirar_nome

NOMES = ("sputnik", "jarvis")


@pytest.mark.parametrize("ouvido, ativou, sai", [
    ("Sputnik, abre o navegador.", True, "Abre o navegador."),
    ("Ei, Sputnik abre o navegador", True, "Abre o navegador"),
    ("Hey Jarvis, que horas são?", True, "Que horas são?"),
    ("Escutinique, me lembra de ligar.", True, "Me lembra de ligar."),
    ("Spook Nick abre o navegador.", True, "Abre o navegador."),
    ("não sei não. Sputnik, para tudo.", True, "Para tudo."),
    ("não sei, o Sputnik é bom.", False, "Não sei, o Sputnik é bom."),
    ("Sputnik, para.", False, "Para."),
    ("E de Ervis, abre o navegador.", True, "Abre o navegador."),
    ("Abre o Spotify.", True, "Abre o Spotify."),
    ("Abre o Spotify.", False, "Abre o Spotify."),
    ("Ei, Sputnik!", True, ""),
])
def test_tira_a_palavra_de_ativacao(ouvido, ativou, sai):
    assert tirar_nome(ouvido, NOMES, ativou) == sai


@pytest.mark.parametrize("n, fala", [
    (0, "zero"), (21, "vinte e um"), (100, "cem"), (101, "cento e um"), (1000, "mil"),
    (1100, "mil e cem"), (1234, "mil duzentos e trinta e quatro"), (2026, "dois mil e vinte e seis"),
    (1_000_000, "um milhão"), (2_000_500, "dois milhões e quinhentos"), (-5, "menos cinco"),
])
def test_numero_por_extenso(n, fala):
    assert extenso(n) == fala


@pytest.mark.parametrize("texto, fala", [
    ("Está em R$ 5,43.", "Está em cinco reais e quarenta e três centavos."),
    ("R$ 1.000.000,00", "um milhão de reais."),
    ("R$ 2,5 milhões", "dois vírgula cinco milhões de reais."),
    ("R$ 0,01", "um centavo."),
    ("Subiu 1,2%.", "Subiu um vírgula dois por cento."),
    ("Dia 01/12/2026 às 14h30.",
     "Dia primeiro de dezembro de dois mil e vinte e seis às catorze e trinta."),
    ("Em 2026-12-28, 21:05.",
     "Em vinte e oito de dezembro de dois mil e vinte e seis, vinte e uma e cinco."),
    ("São 2 horas e 2 dias.", "São duas horas e dois dias."),
    ("Restam 45,3 GB.", "Restam quarenta e cinco vírgula três gigabytes."),
    ("Faz -3 °C.", "Faz menos três graus."),
    ("De 10-20 km/h.", "De dez a vinte quilômetros por hora."),
    ("A 2ª via.", "A segunda via."),
    ("IP 10.0.0.1", "IP dez ponto zero ponto zero ponto um."),
    ("**Pronto!** Veja [o site](https://exemplo.com/a?b=1).", "Pronto!|Veja o site."),
    ("Fica em https://exemplo.com/x", "Fica em."),
    ("Feito 😀 ✅", "Feito."),
    ("# Título\n- um item\n- outro\n```\nrm -rf /\n```", "Título.|um item.|outro."),
    ("Está em /home/alguem/Documentos/contrato.pdf", "Está em contrato.pdf."),
    ("O Sr. Silva chegou.", "O Sr. Silva chegou."),
    ("```python\nprint(1)\n```", ""),
])
def test_texto_para_a_voz(texto, fala):
    assert "|".join(frases(texto)) == fala


def test_frase_longa_e_cortada_na_virgula():
    partes = frases("Primeiro isso, " * 40 + "fim.")
    assert len(partes) > 2 and all(len(p) <= 221 for p in partes)
