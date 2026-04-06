from dataclasses import dataclass


@dataclass
class TelegramYouResumeHandler:
    """
    Adaptador ligero para integracion futura con AstroBot.
    No toca el bot existente hasta validar la app principal.
    """

    process_command: str = "/youtube"

    def usage_text(self) -> str:
        return "/youtube [URL]"
