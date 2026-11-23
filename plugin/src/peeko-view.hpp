#pragma once

// Source privée « peeko_view » : affiche une autre source (en pratique une scène d'OBS), nette ou floutée.
// Elle sert au canevas vertical en mode plein écran, sans ajouter de filtre sur les sources du streamer.
//   réglages : "source" (nom de la source à afficher), "blur" (true = fond flouté et assombri)
namespace peeko {

constexpr const char *kViewSourceId = "peeko_view";

void registerViewSource();

} // namespace peeko
