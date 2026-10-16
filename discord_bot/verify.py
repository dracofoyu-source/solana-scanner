"""The ✅ gate (owner, 16 Oct): pure decisions, no Discord calls -- app.py carries them out.

A member who clicks ✅ under the bot's verify message gets the configured role (e.g. "member"); the owner's channel
permissions decide what that role unlocks. Removing the ✅ takes the role away again. Reactions stay on the message
while the bot is off, so at start the bot gives the role to everyone who clicked meanwhile (it only adds: a ✅ removed
while the bot was off can't be seen without Discord's privileged member list)."""
from dataclasses import dataclass

EMOJI = "✅"   # ✅


POWERFUL = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_messages", "kick_members",
            "ban_members", "moderate_members")


@dataclass(frozen=True)
class RoleInfo:
    id: int
    name: str
    position: int
    powerful: bool = False          # has any POWERFUL permission


def pick_role(roles, name):
    """-> (role, None) or (None, problem). The name must match exactly one role: with two roles of the same name the
    bot would have to guess which one the channel permissions use."""
    same = [r for r in roles if r.name == name]
    if not same:
        return None, f"no role named {name!r}"
    if len(same) > 1:
        return None, f"{len(same)} roles are named {name!r} -- rename all but one so the bot knows which to give"
    return same[0], None


def unsafe_role(role):
    """A safety rail: anyone can click ✅, so the gate never hands out a role with admin or moderator powers."""
    if role.powerful:
        return f"role {role.name!r} has admin or moderator powers -- the gate only gives an ordinary role"
    return None


def permission_problem(role, bot_top_position, bot_can_manage_roles):
    """What stops the bot from giving `role`, in plain words, or None. Discord only lets a bot give roles that sit
    below its own highest role in Server Settings -> Roles."""
    if not bot_can_manage_roles:
        return "the bot's role needs the 'Manage Roles' permission (Server Settings -> Roles)"
    if bot_top_position <= role.position:
        return f"drag the bot's role above {role.name!r} in Server Settings -> Roles"
    return None


def reaction_action(message_id, emoji, user_id, user_is_bot, added, gate_message_id, bot_user_id):
    """One reaction event -> "add" / "remove" / None. Only ✅ on the verify message, only from people (not bots)."""
    if gate_message_id is None or str(message_id) != str(gate_message_id):
        return None
    if emoji != EMOJI or user_is_bot or user_id == bot_user_id:
        return None
    return "add" if added else "remove"
