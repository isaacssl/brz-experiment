"""
Varredura simples de Canvas do Braze.

1. Lista todos os Canvas (GET /canvas/list)
2. Para cada Canvas, busca o resumo de envios no período (GET /canvas/data_summary)
3. Soma as mensagens enviadas por canal e multiplica pelo custo por mensagem
4. Mostra o total por Canvas e o total geral, e salva um CSV

Uso:
    set BRAZE_API_KEY=xxxx
    set BRAZE_REST_ENDPOINT=https://rest.iad-01.braze.com
    python scan_canvas.py --inicio 2026-11-01 --fim 2026-11-30
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import requests

# ---------------------------------------------------------------------------
# Configuração de custo (ajuste aqui)
# ---------------------------------------------------------------------------
CUSTO_PADRAO: float = 1.0  # custo (créditos) por mensagem quando o canal não está no dicionário
CUSTO_POR_CANAL: dict[str, float] = {
    # "email": 1.0,
    # "sms": 1.0,
    # "ios_push": 1.0,
    # "android_push": 1.0,
    # "webhook": 1.0,
}


# ---------------------------------------------------------------------------
# Modelos
# ---------------------------------------------------------------------------
@dataclass
class Canvas:
    id: str
    name: str


@dataclass
class ResultadoCanvas:
    canvas: Canvas
    mensagens_por_canal: dict[str, int] = field(default_factory=dict)

    @property
    def total_mensagens(self) -> int:
        return sum(self.mensagens_por_canal.values())

    @property
    def custo(self) -> float:
        return sum(
            qtd * CUSTO_POR_CANAL.get(canal, CUSTO_PADRAO)
            for canal, qtd in self.mensagens_por_canal.items()
        )


# ---------------------------------------------------------------------------
# Cliente Braze
# ---------------------------------------------------------------------------
class BrazeClient:
    def __init__(self, api_key: str, rest_endpoint: str) -> None:
        self.base_url = rest_endpoint.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for tentativa in range(5):
            resp = self.session.get(f"{self.base_url}{path}", params=params, timeout=30)
            if resp.status_code == 429:  # rate limit: espera e tenta de novo
                espera = 2 ** tentativa
                print(f"  rate limit, aguardando {espera}s...", file=sys.stderr)
                time.sleep(espera)
                continue
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        raise RuntimeError(f"Falhou após várias tentativas: {path}")

    def listar_canvas(self) -> list[Canvas]:
        """Pagina /canvas/list (100 por página) até acabar."""
        canvases: list[Canvas] = []
        page = 0
        while True:
            data = self._get("/canvas/list", {"page": page, "include_archived": "false"})
            lote = data.get("canvases", [])
            canvases.extend(Canvas(id=c["id"], name=c["name"]) for c in lote)
            if len(lote) < 100:
                break
            page += 1
        return canvases

    def resumo_canvas(self, canvas_id: str, inicio: datetime, fim: datetime) -> dict[str, Any]:
        return self._get(
            "/canvas/data_summary",
            {
                "canvas_id": canvas_id,
                "starting_at": inicio.isoformat(),
                "ending_at": fim.isoformat(),
                "include_step_breakdown": "true",
            },
        )


# ---------------------------------------------------------------------------
# Lógica
# ---------------------------------------------------------------------------
def contar_mensagens(resumo: dict[str, Any]) -> dict[str, int]:
    """
    Soma o campo 'sent' de cada canal em cada step.
    Formato esperado:
      data.step_stats.<step_id>.messages.<canal> = [ {"sent": N, ...}, ... ]
    In-app message não tem 'sent', então usa 'impressions'.
    """
    por_canal: dict[str, int] = defaultdict(int)
    steps: dict[str, Any] = resumo.get("data", {}).get("step_stats", {}) or {}
    for step in steps.values():
        for canal, stats_list in (step.get("messages") or {}).items():
            for stats in stats_list:
                qtd = stats.get("sent", stats.get("impressions", 0)) or 0
                por_canal[canal] += int(qtd)
    return dict(por_canal)


def parse_data(valor: str) -> datetime:
    return datetime.fromisoformat(valor).replace(tzinfo=timezone.utc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Varredura de custo de Canvas no Braze")
    parser.add_argument("--inicio", required=True, help="Data inicial (YYYY-MM-DD)")
    parser.add_argument("--fim", required=True, help="Data final (YYYY-MM-DD)")
    parser.add_argument("--saida", default="canvas_custos.csv", help="Arquivo CSV de saída")
    args = parser.parse_args()

    api_key = os.environ.get("BRAZE_API_KEY")
    endpoint = os.environ.get("BRAZE_REST_ENDPOINT")
    if not api_key or not endpoint:
        sys.exit("Defina BRAZE_API_KEY e BRAZE_REST_ENDPOINT nas variáveis de ambiente.")

    inicio = parse_data(args.inicio)
    fim = parse_data(args.fim).replace(hour=23, minute=59, second=59)

    client = BrazeClient(api_key, endpoint)

    print("Listando canvas...")
    canvases = client.listar_canvas()
    print(f"{len(canvases)} canvas encontrados.\n")

    resultados: list[ResultadoCanvas] = []
    for i, canvas in enumerate(canvases, start=1):
        print(f"[{i}/{len(canvases)}] {canvas.name}")
        try:
            resumo = client.resumo_canvas(canvas.id, inicio, fim)
        except requests.HTTPError as e:
            print(f"  erro: {e}", file=sys.stderr)
            continue
        r = ResultadoCanvas(canvas=canvas, mensagens_por_canal=contar_mensagens(resumo))
        print(f"  mensagens: {r.total_mensagens}  custo: {r.custo:,.2f}")
        resultados.append(r)

    resultados.sort(key=lambda r: r.custo, reverse=True)

    with open(args.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["canvas_id", "canvas_nome", "total_mensagens", "por_canal", "custo"])
        for r in resultados:
            por_canal = "; ".join(f"{c}={q}" for c, q in sorted(r.mensagens_por_canal.items()))
            w.writerow([r.canvas.id, r.canvas.name, r.total_mensagens, por_canal, f"{r.custo:.2f}"])

    total_msgs = sum(r.total_mensagens for r in resultados)
    total_custo = sum(r.custo for r in resultados)
    print("\n" + "=" * 60)
    print(f"Período: {args.inicio} a {args.fim}")
    print(f"Canvas analisados: {len(resultados)}")
    print(f"Total de mensagens: {total_msgs:,}")
    print(f"Custo total estimado: {total_custo:,.2f}")
    print(f"CSV salvo em: {os.path.abspath(args.saida)}")


if __name__ == "__main__":
    main()
