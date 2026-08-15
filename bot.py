import os
import discord
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


@bot.event
async def on_ready():
    print(f"Bot conectat ca {bot.user}")

    try:
        synced = await bot.tree.sync()
        print(f"Au fost sincronizate {len(synced)} comenzi slash.")
    except Exception as e:
        print(f"Eroare la sincronizarea comenzilor: {e}")


@bot.tree.command(
    name="ping",
    description="Verifică dacă botul funcționează."
)
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)

    await interaction.response.send_message(
        f"🏓 Pong! `{latency}ms`"
    )


bot.run(TOKEN)