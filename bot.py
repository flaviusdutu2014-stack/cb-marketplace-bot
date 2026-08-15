import os
import json
import io
import random
import asyncio
import discord

from discord.ext import commands, tasks
from discord import app_commands

TOKEN = os.getenv("DISCORD_TOKEN")

CONFIG_FILE = "config.json"
GIVEAWAY_FILE = "giveaways.json"


# =========================================================
# FILE HELPERS
# =========================================================

def load_json(filename, default):
    if not os.path.exists(filename):
        return default

    try:
        with open(filename, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(filename, data):
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


config = load_json(CONFIG_FILE, {})
giveaways = load_json(GIVEAWAY_FILE, {})


# =========================================================
# BOT
# =========================================================

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


# =========================================================
# COLORS
# =========================================================

EMBED_COLOR = discord.Color.from_rgb(20, 35, 70)


# =========================================================
# TICKET VIEW
# =========================================================

class TicketSelect(discord.ui.Select):

    def __init__(self):
        options = [
            discord.SelectOption(
                label="Purchase",
                description="Open a ticket for a purchase.",
                emoji="🛒",
                value="purchase"
            ),
            discord.SelectOption(
                label="Technical Support",
                description="Get technical help.",
                emoji="🛠️",
                value="technical"
            ),
            discord.SelectOption(
                label="Partnerships",
                description="Open a partnership ticket.",
                emoji="🤝",
                value="partnerships"
            ),
            discord.SelectOption(
                label="Claim Prize",
                description="Claim a giveaway prize.",
                emoji="🎁",
                value="claim"
            )
        ]

        super().__init__(
            placeholder="🎫 Select your ticket category...",
            options=options,
            custom_id="ticket_select",
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):

        guild = interaction.guild
        user = interaction.user
        ticket_type = self.values[0]

        guild_config = config.get(str(guild.id))

        if not guild_config:
            await interaction.response.send_message(
                "❌ The ticket system has not been configured yet.",
                ephemeral=True
            )
            return

        # Prevent duplicate tickets
        for channel in guild.text_channels:
            if channel.topic and f"ticket-owner:{user.id}" in channel.topic:
                await interaction.response.send_message(
                    f"❌ You already have an open ticket: {channel.mention}",
                    ephemeral=True
                )
                return

        category_ids = guild_config.get("ticket_categories", {})
        category_id = category_ids.get(ticket_type)

        category = guild.get_channel(category_id) if category_id else None

        if category is None:
            await interaction.response.send_message(
                "❌ Ticket category not found. Run `/setup` again.",
                ephemeral=True
            )
            return

        staff_role = guild.get_role(guild_config.get("staff_role_id"))

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(
                view_channel=False
            ),
            user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                manage_channels=True,
                read_message_history=True
            )
        }

        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_messages=True
            )

        names = {
            "purchase": "purchase",
            "technical": "technical-support",
            "partnerships": "partnerships",
            "claim": "claim-prize"
        }

        channel_name = f"{names[ticket_type]}-{user.name}".lower()
        channel_name = channel_name.replace(" ", "-")[:90]

        channel = await guild.create_text_channel(
            name=f"🎫・{channel_name}",
            category=category,
            overwrites=overwrites,
            topic=f"ticket-owner:{user.id} | type:{ticket_type}"
        )

        embed = discord.Embed(
            title="🎫 Ticket Opened",
            description=(
                f"Welcome {user.mention}!\n\n"
                "A staff member will assist you shortly.\n\n"
                f"**Category:** `{ticket_type}`\n"
                f"**User:** {user.mention}\n\n"
                "Please explain your issue clearly."
            ),
            color=EMBED_COLOR
        )

        embed.set_footer(text="CB Marketplace • Support")

        await channel.send(
            content=(
                f"{user.mention} "
                f"{staff_role.mention if staff_role else ''}"
            ),
            embed=embed,
            view=CloseTicketView()
        )

        await interaction.response.send_message(
            f"✅ Your ticket has been created: {channel.mention}",
            ephemeral=True
        )


class TicketView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketSelect())


# =========================================================
# CLOSE TICKET
# =========================================================

class CloseConfirmView(discord.ui.View):

    def __init__(self, channel):
        super().__init__(timeout=60)
        self.channel = channel

    @discord.ui.button(
        label="Confirm",
        emoji="✅",
        style=discord.ButtonStyle.danger
    )
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        channel = self.channel

        await interaction.response.send_message(
            "🔒 Closing ticket...",
            ephemeral=True
        )

        await create_transcript(channel)

        await asyncio.sleep(2)

        try:
            await channel.delete()
        except discord.NotFound:
            pass

    @discord.ui.button(
        label="Cancel",
        emoji="❌",
        style=discord.ButtonStyle.secondary
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        await interaction.response.edit_message(
            content="❌ Ticket closing cancelled.",
            embed=None,
            view=None
        )


class CloseTicketView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Close Ticket",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="close_ticket"
    )
    async def close_ticket(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        channel = interaction.channel

        await interaction.response.send_message(
            "Are you sure you want to close this ticket?",
            view=CloseConfirmView(channel),
            ephemeral=True
        )


# =========================================================
# TRANSCRIPT
# =========================================================

async def create_transcript(channel):

    guild = channel.guild
    guild_config = config.get(str(guild.id))

    if not guild_config:
        return

    logs_channel = guild.get_channel(
        guild_config.get("logs_channel_id")
    )

    if not logs_channel:
        return

    lines = []

    async for message in channel.history(
        limit=None,
        oldest_first=True
    ):
        timestamp = message.created_at.strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        content = message.content or "[Embed/Button/Attachment]"

        lines.append(
            f"[{timestamp}] {message.author} ({message.author.id}): {content}"
        )

    transcript = "\n".join(lines)

    file = discord.File(
        io.BytesIO(transcript.encode("utf-8")),
        filename=f"{channel.name}-transcript.txt"
    )

    embed = discord.Embed(
        title="📝 Ticket Closed",
        description=(
            f"**Channel:** `{channel.name}`\n"
            f"**Closed by:** {channel.guild.me.mention}"
        ),
        color=EMBED_COLOR
    )

    await logs_channel.send(
        embed=embed,
        file=file
    )


# =========================================================
# GIVEAWAY
# =========================================================

class GiveawayView(discord.ui.View):

    def __init__(self, giveaway_id):
        super().__init__(timeout=None)
        self.giveaway_id = giveaway_id

        button = discord.ui.Button(
            label="Enter Giveaway",
            emoji="🎉",
            style=discord.ButtonStyle.success,
            custom_id=f"giveaway:{giveaway_id}"
        )

        button.callback = self.enter_giveaway
        self.add_item(button)

    async def enter_giveaway(self, interaction):

        giveaway = giveaways.get(self.giveaway_id)

        if not giveaway:
            await interaction.response.send_message(
                "❌ This giveaway no longer exists.",
                ephemeral=True
            )
            return

        if giveaway["ended"]:
            await interaction.response.send_message(
                "❌ This giveaway has ended.",
                ephemeral=True
            )
            return

        user_id = interaction.user.id

        if user_id in giveaway["entries"]:
            giveaway["entries"].remove(user_id)

            save_json(
                GIVEAWAY_FILE,
                giveaways
            )

            await interaction.response.send_message(
                "❌ You left the giveaway.",
                ephemeral=True
            )

        else:
            giveaway["entries"].append(user_id)

            save_json(
                GIVEAWAY_FILE,
                giveaways
            )

            await interaction.response.send_message(
                "🎉 You entered the giveaway!",
                ephemeral=True
            )


@tasks.loop(seconds=10)
async def giveaway_checker():

    now = discord.utils.utcnow().timestamp()

    changed = False

    for giveaway_id, giveaway in list(giveaways.items()):

        if giveaway["ended"]:
            continue

        if now < giveaway["end_time"]:
            continue

        giveaway["ended"] = True
        changed = True

        guild = bot.get_guild(giveaway["guild_id"])

        if not guild:
            continue

        channel = guild.get_channel(
            giveaway["channel_id"]
        )

        if not channel:
            continue

        winners_count = giveaway["winners"]

        entries = giveaway["entries"].copy()

        if not entries:
            await channel.send(
                f"🎉 Giveaway for **{giveaway['prize']}** ended!\n"
                "❌ There were no valid entries."
            )
            continue

        random.shuffle(entries)

        winners = entries[:winners_count]

        mentions = []

        for winner_id in winners:
            mentions.append(f"<@{winner_id}>")

        await channel.send(
            f"🎉 **GIVEAWAY ENDED!**\n\n"
            f"🏆 Prize: **{giveaway['prize']}**\n"
            f"🎉 Winner(s): {', '.join(mentions)}"
        )

    if changed:
        save_json(
            GIVEAWAY_FILE,
            giveaways
        )


# =========================================================
# SETUP
# =========================================================

@bot.tree.command(
    name="setup",
    description="Set up the CB Marketplace systems."
)
@app_commands.describe(
    staff_role="The role that can manage tickets."
)
@app_commands.checks.has_permissions(administrator=True)
async def setup(
    interaction: discord.Interaction,
    staff_role: discord.Role
):

    guild = interaction.guild

    await interaction.response.defer(
        ephemeral=True
    )

    # Main categories
    ticket_category_names = {
        "purchase": "🛒 PURCHASE",
        "technical": "🛠️ TECHNICAL SUPPORT",
        "partnerships": "🤝 PARTNERSHIPS",
        "claim": "🎁 CLAIM PRIZE"
    }

    category_ids = {}

    for key, name in ticket_category_names.items():

        category = discord.utils.get(
            guild.categories,
            name=name
        )

        if category is None:
            category = await guild.create_category(name)

        category_ids[key] = category.id

    # Information category
    info_category = discord.utils.get(
        guild.categories,
        name="📋 INFORMATION"
    )

    if info_category is None:
        info_category = await guild.create_category(
            "📋 INFORMATION"
        )

    # Logs category
    logs_category = discord.utils.get(
        guild.categories,
        name="📝 LOGS"
    )

    if logs_category is None:
        logs_category = await guild.create_category(
            "📝 LOGS"
        )

    # Welcome channel
    welcome_channel = discord.utils.get(
        guild.text_channels,
        name="welcome"
    )

    if welcome_channel is None:
        welcome_channel = await guild.create_text_channel(
            "welcome",
            category=info_category
        )

    # Logs channel
    logs_channel = discord.utils.get(
        guild.text_channels,
        name="ticket-logs"
    )

    if logs_channel is None:
        logs_channel = await guild.create_text_channel(
            "ticket-logs",
            category=logs_category
        )

    # Ticket panel channel
    ticket_channel = discord.utils.get(
        guild.text_channels,
        name="tickets"
    )

    if ticket_channel is None:
        ticket_channel = await guild.create_text_channel(
            "tickets",
            category=info_category
        )

    # Save config
    config[str(guild.id)] = {
        "staff_role_id": staff_role.id,
        "ticket_categories": category_ids,
        "welcome_channel_id": welcome_channel.id,
        "logs_channel_id": logs_channel.id,
        "ticket_panel_channel_id": ticket_channel.id
    }

    save_json(
        CONFIG_FILE,
        config
    )

    # Ticket panel
    embed = discord.Embed(
        title="🎫 CB Marketplace Tickets",
        description=(
            "Need help?\n\n"
            "Select the category that matches your request "
            "from the menu below.\n\n"
            "🛒 **Purchase**\n"
            "For purchases and orders.\n\n"
            "🛠️ **Technical Support**\n"
            "For technical problems.\n\n"
            "🤝 **Partnerships**\n"
            "For partnership requests.\n\n"
            "🎁 **Claim Prize**\n"
            "For claiming giveaway prizes."
        ),
        color=EMBED_COLOR
    )

    embed.set_footer(
        text="CB Marketplace • Support"
    )

    await ticket_channel.send(
        embed=embed,
        view=TicketView()
    )

    await interaction.followup.send(
        "✅ **CB Marketplace setup completed!**\n\n"
        f"🎫 Tickets: {ticket_channel.mention}\n"
        f"👋 Welcome: {welcome_channel.mention}\n"
        f"📝 Logs: {logs_channel.mention}\n"
        f"👮 Staff: {staff_role.mention}",
        ephemeral=True
    )


# =========================================================
# PAYPAL
# =========================================================

@bot.tree.command(
    name="paypal",
    description="Show the PayPal payment information."
)
async def paypal(interaction: discord.Interaction):

    embed = discord.Embed(
        title="💳 PayPal",
        description=(
            "For PayPal payments, please contact the owner "
            "through a ticket.\n\n"
            "🎫 Open a **Purchase** ticket and staff will "
            "provide the correct payment information."
        ),
        color=EMBED_COLOR
    )

    await interaction.response.send_message(
        embed=embed
    )


# =========================================================
# TOS
# =========================================================

@bot.tree.command(
    name="tos",
    description="Show the CB Marketplace Terms of Service."
)
async def tos(interaction: discord.Interaction):

    embed = discord.Embed(
        title="📜 CB Marketplace — Terms of Service",
        description=(
            "**1. Payments**\n"
            "All payments must be completed using the "
            "payment method provided by the staff.\n\n"

            "**2. Purchases**\n"
            "Please verify your order before completing payment.\n\n"

            "**3. Refunds**\n"
            "Refunds are handled according to the individual "
            "product/service conditions.\n\n"

            "**4. Scams**\n"
            "CB Marketplace is not responsible for payments "
            "sent outside official staff instructions.\n\n"

            "**5. Tickets**\n"
            "Do not spam or abuse the ticket system.\n\n"

            "**6. Staff**\n"
            "Staff decisions regarding moderation and tickets "
            "must be respected.\n\n"

            "**7. Rules**\n"
            "By using CB Marketplace, you agree to follow "
            "the server rules and these Terms of Service."
        ),
        color=EMBED_COLOR
    )

    await interaction.response.send_message(
        embed=embed
    )


# =========================================================
# GIVEAWAY COMMAND
# =========================================================

@bot.tree.command(
    name="giveaway",
    description="Start a giveaway."
)
@app_commands.describe(
    prize="The giveaway prize.",
    duration="Duration in minutes.",
    winners="Number of winners."
)
@app_commands.checks.has_permissions(
    administrator=True
)
async def giveaway(
    interaction: discord.Interaction,
    prize: str,
    duration: int,
    winners: int
):

    if duration < 1:
        await interaction.response.send_message(
            "❌ Duration must be at least 1 minute.",
            ephemeral=True
        )
        return

    if winners < 1:
        await interaction.response.send_message(
            "❌ There must be at least 1 winner.",
            ephemeral=True
        )
        return

    giveaway_id = str(
        interaction.id
    )

    end_time = (
        discord.utils.utcnow().timestamp()
        + duration * 60
    )

    giveaways[giveaway_id] = {
        "guild_id": interaction.guild.id,
        "channel_id": interaction.channel.id,
        "prize": prize,
        "winners": winners,
        "end_time": end_time,
        "entries": [],
        "ended": False
    }

    save_json(
        GIVEAWAY_FILE,
        giveaways
    )

    embed = discord.Embed(
        title="🎉 GIVEAWAY",
        description=(
            f"🏆 **Prize:** {prize}\n\n"
            f"👑 **Winners:** {winners}\n"
            f"⏰ **Duration:** {duration} minute(s)\n\n"
            "Click the button below to enter!"
        ),
        color=EMBED_COLOR
    )

    await interaction.response.send_message(
        embed=embed,
        view=GiveawayView(giveaway_id)
    )


# =========================================================
# WELCOME
# =========================================================

@bot.event
async def on_member_join(member):

    guild_config = config.get(
        str(member.guild.id)
    )

    if not guild_config:
        return

    channel = member.guild.get_channel(
        guild_config.get("welcome_channel_id")
    )

    if not channel:
        return

    embed = discord.Embed(
        title="👋 Welcome!",
        description=(
            f"Welcome {member.mention} to **{member.guild.name}**!\n\n"
            "Please read the server information and Terms of Service.\n"
            "If you need help, open a ticket."
        ),
        color=EMBED_COLOR
    )

    embed.set_thumbnail(
        url=member.display_avatar.url
    )

    await channel.send(
        embed=embed
    )


# =========================================================
# ERRORS
# =========================================================

@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error
):

    if isinstance(
        error,
        app_commands.errors.MissingPermissions
    ):
        message = (
            "❌ You don't have permission to use this command."
        )

    elif isinstance(
        error,
        app_commands.errors.CheckFailure
    ):
        message = (
            "❌ You don't have permission to use this command."
        )

    else:
        print(f"Command error: {error}")
        message = (
            "❌ An error occurred while executing this command."
        )

    try:
        if interaction.response.is_done():
            await interaction.followup.send(
                message,
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                message,
                ephemeral=True
            )
    except Exception:
        pass


# =========================================================
# READY
# =========================================================

@bot.event
async def on_ready():

    print(f"Bot connected as {bot.user}")

    try:
        synced = await bot.tree.sync()

        print(
            f"Synced {len(synced)} slash commands."
        )

    except Exception as e:
        print(
            f"Slash command sync error: {e}"
        )

    # Persistent views
    bot.add_view(TicketView())
    bot.add_view(CloseTicketView())

    for giveaway_id, giveaway_data in giveaways.items():

        if not giveaway_data["ended"]:
            bot.add_view(
                GiveawayView(giveaway_id)
            )

    if not giveaway_checker.is_running():
        giveaway_checker.start()

    print("CB Marketplace bot is ready!")


# =========================================================
# RUN
# =========================================================

if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN is missing from Railway Variables."
    )

bot.run(TOKEN)
