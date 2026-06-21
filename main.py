from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict
import itertools
import random
from supabase import create_client, Client

import os
from dotenv import load_dotenv

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 🌟 Supabaseの設定（先ほどメモしたものを以下の "" の中に貼り付けてください）
load_dotenv()
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

# データベースと接続！
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)


class PlayerData(BaseModel):
    players: Dict[str, int]


class ResultData(BaseModel):
    players: Dict[str, int]
    teamA: List[str]
    teamB: List[str]
    winner: str


# 🌟 新機能：データベースから現在のプレイヤー情報を取得する
@app.get("/api/players")
def get_players():
    # Supabaseの「players」テーブルから全データを取得して返す
    response = supabase.table("players").select("*").order("id").execute()
    return response.data


# 🌟 新機能：データベースから過去の戦績履歴を取得する
@app.get("/api/history")
def get_history():
    response = supabase.table("history").select("*").order("id", desc=True).execute()
    return response.data


# チーム分けロジック（変更なし）
def generate_teams_logic(players: Dict[str, int]):
    names = list(players.keys())
    n = len(names)
    if n < 2:
        return {"teamA": names, "teamB": [], "spectators": [], "avgA": 0, "avgB": 0}
    team_size = n // 2
    spectator_count = n % 2
    candidates = []
    spectator_combos = (
        list(itertools.combinations(names, spectator_count))
        if spectator_count > 0
        else [()]
    )
    for specs in spectator_combos:
        active_players = list(set(names) - set(specs))
        for team1 in itertools.combinations(active_players, team_size):
            team2 = tuple(set(active_players) - set(team1))
            rates1 = sorted([players[p] for p in team1], reverse=True)
            rates2 = sorted([players[p] for p in team2], reverse=True)
            score = sum(abs(a - b) for a, b in zip(rates1, rates2))
            candidates.append((score, team1, team2, specs))
    candidates.sort(key=lambda x: x[0])
    top_candidates = candidates[: max(1, len(candidates) // 5)]
    _, t1, t2, specs = random.choice(top_candidates)
    avg1 = sum(players[p] for p in t1) / len(t1) if t1 else 0
    avg2 = sum(players[p] for p in t2) / len(t2) if t2 else 0
    return {
        "teamA": t1,
        "teamB": t2,
        "spectators": specs,
        "avgA": round(avg1, 1),
        "avgB": round(avg2, 1),
    }


@app.post("/api/make_teams")
def make_teams_endpoint(data: PlayerData):
    return generate_teams_logic(data.players)


# 🌟 大幅変更：勝敗結果をデータベースに保存する
@app.post("/api/update_rates")
def update_rates_endpoint(data: ResultData):
    players = data.players
    teamA = data.teamA
    teamB = data.teamB
    winner = data.winner

    sumA = sum(players[p] for p in teamA)
    sumB = sum(players[p] for p in teamB)
    diff = (sumB - sumA) if winner == "A" else (sumA - sumB)
    base_change = max(4, min(int(16 + (diff / 50)), 32))

    winners = teamA if winner == "A" else teamB
    losers = teamB if winner == "A" else teamA

    win_details, lose_details = [], []

    # 1. データベースから現在の最新のプレイヤー情報を取得
    db_players = supabase.table("players").select("*").execute().data
    player_dict = {p["name"]: p for p in db_players}
    new_players_rates = {}

    # 2. 勝者のデータ更新
    for p in winners:
        if p in player_dict:
            fluctuation = random.randint(-2, 3)
            actual_change = base_change + fluctuation
            new_rate = player_dict[p]["rate"] + actual_change
            new_wins = player_dict[p]["wins"] + 1

            # Supabaseのデータを更新
            supabase.table("players").update({"rate": new_rate, "wins": new_wins}).eq(
                "name", p
            ).execute()
            win_details.append(f"{p}(+{actual_change})")
            new_players_rates[p] = new_rate

    # 3. 敗者のデータ更新
    for p in losers:
        if p in player_dict:
            fluctuation = random.randint(-3, 2)
            actual_change = base_change + fluctuation
            new_rate = player_dict[p]["rate"] - actual_change

            # Supabaseのデータを更新
            supabase.table("players").update({"rate": new_rate}).eq("name", p).execute()
            lose_details.append(f"{p}(-{actual_change})")
            new_players_rates[p] = new_rate

    # 試合に参加していない人のレートも維持して返すための処理
    for p in players:
        if p not in new_players_rates and p in player_dict:
            new_players_rates[p] = player_dict[p]["rate"]

    # 4. 試合履歴をデータベースに保存
    from datetime import datetime

    history_record = {
        "time": datetime.now().strftime("%H:%M"),
        "winner": winner,
        "avg_a": sum(players[p] for p in teamA) / len(teamA) if teamA else 0,
        "avg_b": sum(players[p] for p in teamB) / len(teamB) if teamB else 0,
        "details_a": win_details if winner == "A" else lose_details,
        "details_b": win_details if winner == "B" else lose_details,
    }
    supabase.table("history").insert(history_record).execute()

    # React側に結果を返す
    return {
        "new_players": new_players_rates,
        "win_details": win_details,
        "lose_details": lose_details,
    }
