import os
import logging
import pandas as pd
from chalice import Chalice, Rate, Response
from chalicelib.shared_logic import (
    get_steam_player_count, 
    get_latest_update_info, 
    generate_player_plot, 
    upload_to_s3,
    TARGET_GAMES,
    S3_BUCKET
)

# Initialize Chalice app and logging
app = Chalice(app_name='SteamTracker')
app.log.setLevel(logging.INFO)

# --- 1. THE WORKER (Render on Write Pattern) ---
@app.schedule(Rate(30, unit=Rate.MINUTES))
def periodic_ingestion(event):
    """
    Scheduled task to fetch data and update the plot in S3.
    This fulfills the 'Render on write' requirement.
    """
    app.log.info("Starting scheduled ingestion and plot generation.")
    all_results = []

    try:
        for app_id, game_name in TARGET_GAMES.items():
            try:
                app.log.info(f"Fetching data for {game_name} ({app_id})")
                
                players = get_steam_player_count(app_id)
                update_info = get_latest_update_info(app_id)
                
                # In a real scenario, you'd call your save_to_dynamodb here
                # save_to_dynamo(game_name, players, update_info['type'])

                all_results.append({
                    "game_name": game_name,
                    "player_count": int(players), # Ensure JSON serializable
                    "update_type": update_info.get('type', 'Unknown')
                })
            except Exception as e:
                app.log.error(f"Failed to process {game_name}: {str(e)}")
                continue

        if not all_results:
            app.log.error("No results collected; skipping plot generation.")
            return {"status": "error", "message": "No data collected"}

        # Generate and upload the plot to a stable S3 URL
        app.log.info("Generating plot from collected data.")
        df = pd.DataFrame(all_results)
        plot_buf = generate_player_plot(df)
        
        if plot_buf:
            # We use a stable filename so the /plot endpoint always returns the same URL
            filename = "latest_steam_trends.png"
            upload_to_s3(plot_buf.getvalue(), filename, "image/png")
            app.log.info(f"Successfully uploaded {filename} to S3.")
        
        return {"status": "success", "games_processed": len(all_results)}

    except Exception as e:
        app.log.error(f"Critical error in periodic_ingestion: {str(e)}")
        return {"status": "error", "message": str(e)}


# --- 2. THE API (Class Bot Contract) ---

@app.route('/')
def index():
    """
    Zone Apex: Must follow the exact Reference Shape for the Discord Bot.
    """
    app.log.info("Index route called.")
    return {
        "about": "Tracks live concurrent players and update types for Steam games.",
        "resources": ["current", "plot", "investigate"]
    }

@app.route('/current')
def current():
    """Returns raw concurrent player counts."""
    app.log.info("Current stats requested.")
    results = []
    try:
        for app_id, game_name in TARGET_GAMES.items():
            count = get_steam_player_count(app_id)
            results.append({"game": game_name, "players": int(count)})
        return {"response": results}
    except Exception as e:
        app.log.error(f"Error in /current: {str(e)}")
        return Response(body={"response": "Error fetching counts"}, status_code=500)

@app.route('/plot')
def plot():
    """
    Returns the stable S3 URL of the last generated plot.
    Pattern 1: Fast response, no heavy rendering in the request.
    """
    app.log.info("Plot URL requested.")
    # This URL should match the filename used in periodic_ingestion
    plot_url = f"https://{S3_BUCKET}.s3.amazonaws.com/latest_steam_trends.png"
    return {"response": plot_url}

@app.route('/investigate/{game_name}')
def investigate(game_name):
    """Checks if the latest update was a bug fix or new content."""
    app.log.info(f"Investigation requested for: {game_name}")
    
    # Reverse lookup for AppID
    target_id = None
    for app_id, name in TARGET_GAMES.items():
        if name.lower() == game_name.lower():
            target_id = app_id
            break
            
    if not target_id:
        return Response(body={"response": f"Game '{game_name}' not found."}, status_code=404)

    try:
        update_info = get_latest_update_info(target_id)
        return {
            "game": game_name,
            "latest_update_title": update_info.get('text', 'N/A'),
            "classification": update_info.get('type', 'Unknown')
        }
    except Exception as e:
        app.log.error(f"Error investigating {game_name}: {str(e)}")
        return Response(body={"response": "Investigation failed"}, status_code=500)
