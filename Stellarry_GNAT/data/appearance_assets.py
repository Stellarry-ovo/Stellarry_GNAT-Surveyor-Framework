"""Project game-returned appearance records onto the shared image library.

This module only resolves images; it never selects a planet's appearance.
"""
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def _grass_preview_table() -> dict[str, dict[str, Any]]:
    manifest = ROOT / "web/assets/game-textures/grass/v701/manifest.json"
    if not manifest.is_file():
        return {}
    payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
    return {
        str(item["native_texture_path"]).replace("\\", "/").upper(): dict(item)
        for item in payload.get("items", ())
    }


@lru_cache(maxsize=1)
def _grass_resource_table() -> dict[str, dict[str, Any]]:
    path = ROOT / "web/assets/game-textures/grass/v701/resource_map.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["resources"]


def grass_texture_records(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve selected native scene nodes to static material preview assets.

    No seed selection occurs here. Unknown descriptors do not fall back to
    all materials in the scene, which would misrepresent another grass type.
    """
    records = []
    seen = set()
    for observation in observations:
        scene = str(observation.get("resource_path") or "").upper()
        resource = _grass_resource_table().get(scene, {})
        nodes = resource.get("descriptor_to_materials", {})
        tokens = [str(token).upper() for token in observation.get("tokens", ())]
        selected_materials = []
        for node, materials in nodes.items():
            name = node.upper()
            selected = (name == "<ROOT>" and not tokens) or any(
                name == token or name.startswith(token + "LOD")
                or name.startswith(token + "_") for token in tokens)
            if selected:
                selected_materials.extend(materials)
        for material in dict.fromkeys(selected_materials):
            for sampler in resource.get("materials", {}).get(material, ()):
                if sampler.get("sampler") != "gDiffuseMap":
                    continue
                texture = str(sampler.get("texture") or "").upper()
                identity = (scene, tuple(tokens), texture)
                if not texture or identity in seen:
                    continue
                seen.add(identity)
                records.append({"scene_path": scene, "texture_paths": [texture],
                                "final_descriptor_id": ",".join(tokens) or "静态草地"})
    return records


def grass_records(row: dict[str, Any]) -> list[dict[str, Any]]:
    # Shared presentation logic: resolve only the texture paths already
    # returned for this request. Missing records must not imply an appearance.
    previews = _grass_preview_table()
    records = []
    for ordinal, source in enumerate(row.get("lush_grass_records") or ()):
        if not isinstance(source, dict):
            continue
        paths = [str(value).replace("\\", "/").upper()
                 for value in source.get("texture_paths", ())]
        diffuse = next((path for path in paths
                        if ".MASKS." not in path and ".NORMAL." not in path), None)
        preview = previews.get(diffuse or "", {})
        url = preview.get("preview_url")
        if url and not (ROOT / "web" / str(url).lstrip("/")).is_file():
            url = None
        scene_name = str(source.get("scene_path") or "GRASS").rsplit("/", 1)[-1].split(".", 1)[0]
        native_name = str(source.get("final_descriptor_name") or
                          source.get("final_descriptor_id") or scene_name)
        variables = list(dict.fromkeys(str(value) for value in (
            source.get("final_descriptor_id"), source.get("final_descriptor_name"),
            source.get("runtime_commit_token")) if value))
        records.append({
            "id": f"grass:{ordinal}:{native_name}", "kind": "grass_texture",
            "native_name": native_name, "translated_name": f"草地外观 · {native_name}",
            "variable_names": variables or [scene_name], "preview_url": url,
        })
    return records
