import os
import boto3
import requests
import pandas as pd
import seaborn as sns
import matplotlib.pyplot as plt
import io
import logging
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

# AWS Configuration
S3_BUCKET = os.environ.get("S3_BUCKET", "steam-tracking-finalproj")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "steam-tracking")

# UPDATED: Mapping is now { "AppID": "Game Name" } 
# This ensures your plot labels the games correctly.
TARGET_GAMES = {
    "1085660": "Destiny 2",
    "1172620": "Sea of Thieves",
    "1151340": "Fallout 76",
    "2357570": "Overwatch 2",
    "1172470": "Apex Legends"
}

# Logger setup
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# ---------------------------------------------------------------------------
# Data Fetching & Storage
# ---------------------------------------------------------------------------

def get_steam_player_count(app_id: str) -> int:
    """Fetches current concurrent players for a specific AppID."""
    url = f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={app_id}"
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        return resp.json()['response'].get('player_count', 0)
    except Exception as e:
        logger.error(f"Failed to fetch players for {app_id}: {e}")
        return 0

def get_latest_update_info(app_id: str) -> dict:
    """Fetches the most recent news item and classifies it."""
    try:
        clean_id = int(app_id)
    except (ValueError, TypeError):
        return {"text": "Invalid App ID", "type": "ERROR"}

    url = f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={clean_id}&count=1&maxlength=500"
    
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        news_items = data.get('appnews', {}).get('newsitems', [])
        
        if not news_items:
            return {"text": "No news found", "type": "N/A"}
        
        latest_news = news_items[0]
        full_text = f"{latest_news.get('title', '')} {latest_news.get('contents', '')}".lower()

        # Classification logic
        content_keywords = ['new', 'expansion', 'season', 'added', 'quest', 'map', 'hero', 'weapon', 'update']
        bug_keywords = ['fix', 'resolved', 'stability', 'crash', 'optimization', 'patch notes', 'improved', 'hotfix']

        if any(word in full_text for word in content_keywords):
            update_type = "NEW CONTENT"
        elif any(word in full_text for word in bug_keywords):
            update_type = "BUG FIX"
        else:
            update_type = "GENERAL ANNOUNCEMENT"

        return {
            "text": latest_news.get('title', 'Untitled Update'), 
            "type": update_type
        }
    except Exception as e:
        logger.error(f"Error fetching news for {app_id}: {e}")
        return {"type": "ERROR", "text": str(e)}

def save_to_dynamodb(game_name: str, player_count: int, update_type: str):
    """Saves a single snapshot to DynamoDB as required by the assignment."""
    dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
    table = dynamodb.Table(DYNAMODB_TABLE)
    
    try:
        table.put_item(Item={
            "game_name": game_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "player_count": int(player_count),
            "update_type": update_type
        })
    except Exception as e:
        logger.error(f"DynamoDB Write Error: {e}")

# ---------------------------------------------------------------------------
# Visualization & S3
# ---------------------------------------------------------------------------

def generate_player_plot(df: pd.DataFrame) -> io.BytesIO | None:
    """Generates a bar plot. Uses log scale if outliers are too large."""
    if df.empty: 
        return None
    
    # Sort for best visual flow
    df = df.sort_values(by="player_count", ascending=False)
    
    sns.set_theme(style="darkgrid", palette="magma")
    fig, ax = plt.subplots(figsize=(12, 7))
    
    bars = sns.barplot(data=df, x="player_count", y="game_name", ax=ax)
    
    # FIX for image_efad29.jpg: Use Log Scale if a game has massive player counts
    # This prevents smaller games from becoming invisible.
    if df['player_count'].max() > 500000:
        ax.set_xscale('log')
        ax.set_xlabel("Concurrent Players (Log Scale)")
    else:
        ax.set_xlabel("Concurrent Players")

    # Add labels for update types
    for i, p in enumerate(bars.patches):
        update_label = df.iloc[i]['update_type']
        ax.annotate(f" Last Update: {update_label}", 
                    (p.get_width(), p.get_y() + p.get_height()/2),
                    xytext=(5, 0), textcoords='offset points', va='center', fontsize=10)

    ax.set_title("Current Steam Player Counts & Latest Update Type")
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120)
    buf.seek(0)
    plt.close(fig)
    return buf

def upload_to_s3(data, key: str, content_type: str = "image/png"):
    """Uploads data to the S3 bucket defined in your .tfvars."""
    s3 = boto3.client("s3", region_name=AWS_REGION)
    try:
        s3.put_object(Bucket=S3_BUCKET, Key=key, Body=data, ContentType=content_type)
        logger.info(f"Successfully uploaded {key} to S3.")
    except Exception as e:
        logger.error(f"S3 Upload Error: {e}")
