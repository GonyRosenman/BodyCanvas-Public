"""Authored worlds. Movement changes spatial material, not an inferred emotion."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    prompt: str
    colors: tuple  # RGB


THEMES = {
    "bloom": Theme("The living garden",
        "A lush impossible garden with giant translucent orchids, flowing turquoise rivers and branching golden filaments, "
        "intricate petal veins and dewdrops, luminous depth, violet shadows, cinematic macro photography, "
        "rich organic textures, ethereal psychedelic light, expansive three dimensional environment",
        ((21, 12, 50), (36, 170, 161), (211, 80, 155), (246, 196, 108))),
    "wonder": Theme("A world of wonder",
        "An enchanted miniature world within an amber paper lantern, tiny floating gardens and iridescent butterflies, "
        "intricate handmade diorama, layered volumetric light, warm amber and lagoon blue, wondrous playful scale, "
        "exquisitely detailed realistic materials, dreamlike cinematic depth",
        ((27, 26, 65), (52, 167, 191), (234, 139, 104), (247, 217, 155))),
    "metamorphosis": Theme("Metamorphosis",
        "A luminous human silhouette unfolding enormous translucent botanical wings above a dark reflective lake, "
        "silk filaments growing from graceful arms, emerald and copper, intricate organic membranes, "
        "radiant volumetric light, visionary cinematic dream, exquisite textured detail, coherent three dimensional scene",
        ((10, 26, 37), (36, 161, 131), (199, 102, 91), (235, 206, 140))),
    "prism": Theme("Prismatic currents",
        "An immense crystalline garden beneath a flowing aurora, liquid opal rivers weaving through coral towers, "
        "spectral glass with prismatic caustics, ultramarine and luminous magenta, intricate branching filaments, "
        "physically detailed translucent materials, psychedelic cinematic dream, deep coherent three dimensional space",
        ((16, 15, 53), (62, 121, 199), (184, 68, 187), (178, 231, 214))),
}
THEMES['ocean']=Theme('Ocean becoming sky','An expansive luminous psychedelic ocean',((8,18,53),(24,126,180),(83,219,198),(244,202,113)))
THEMES['cosmos']=Theme('Desert becoming a universe','An expansive psychedelic desert cosmos',((28,12,49),(115,63,184),(220,114,111),(247,204,115)))
