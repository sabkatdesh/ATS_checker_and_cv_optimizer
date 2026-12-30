"""For tests and local runs without Supabase Auth."""


class MemoryUserAdmin:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_user(self, user_id: str) -> bool:
        if user_id in self.deleted:
            return False
        self.deleted.append(user_id)
        return True
