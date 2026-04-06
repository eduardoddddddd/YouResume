import requests


class JoplinClient:
    def __init__(self, base_url: str, token: str, root_notebook: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.root_notebook = root_notebook

    def _request(self, method: str, path: str, **kwargs):
        params = kwargs.pop("params", {})
        params["token"] = self.token
        response = requests.request(
            method,
            f"{self.base_url}{path}",
            params=params,
            timeout=30,
            **kwargs,
        )
        response.raise_for_status()
        if response.content:
            return response.json()
        return None

    def _find_folder_by_title(self, title: str, parent_id: str | None = None):
        page = 1
        expected_parent = parent_id or ""
        while True:
            data = self._request("GET", "/folders", params={"fields": "id,parent_id,title", "page": page})
            for item in data.get("items", []):
                if item.get("title") == title and item.get("parent_id") == expected_parent:
                    return item
            if not data.get("has_more"):
                return None
            page += 1

    def get_root_notebook(self):
        notebook = self._find_folder_by_title(self.root_notebook)
        if not notebook:
            raise RuntimeError(f"No existe el notebook raiz '{self.root_notebook}' en Joplin")
        return notebook

    def ensure_video_folder(self, title: str) -> str:
        root = self.get_root_notebook()
        folder = self._find_folder_by_title(title, parent_id=root["id"])
        if folder:
            return folder["id"]
        created = self._request("POST", "/folders", json={"title": title, "parent_id": root["id"]})
        return created["id"]

    def upsert_note(self, parent_id: str, title: str, body: str) -> str:
        page = 1
        while True:
            data = self._request(
                "GET",
                "/notes",
                params={"fields": "id,parent_id,title", "page": page, "parent_id": parent_id},
            )
            for item in data.get("items", []):
                if item.get("title") == title and item.get("parent_id") == parent_id:
                    self._request("PUT", f"/notes/{item['id']}", json={"body": body, "title": title})
                    return item["id"]
            if not data.get("has_more"):
                break
            page += 1

        created = self._request("POST", "/notes", json={"parent_id": parent_id, "title": title, "body": body})
        return created["id"]
