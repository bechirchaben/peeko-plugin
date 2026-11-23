#pragma once

#include <QJsonObject>
#include <QString>

// Accès à OBS demandé par le moteur Peeko. À appeler sur le thread UI d'OBS.
namespace peeko::obs {

// {streaming, replayBuffer, recording, currentScene, canvasWidth, canvasHeight}
QJsonObject status();

// Charge d'OBS : processeur, images en retard au rendu et à l'encodage (mesure de l'impact de Peeko).
QJsonObject perf();

// {scenes: [{name}], current}
QJsonObject sceneList();

// {sources: [{name, type, typeName, muted}]} : sources qui ont du son (micro, son du bureau…)
QJsonObject audioSources();

// Sources de premier niveau de la scène `name`, du haut vers le bas de la liste OBS.
// {canvasWidth, canvasHeight, items: [{id, name, type, typeName, visible, rect: {x,y,w,h} | null}]}
// rect : boîte englobante de la source sur le canevas, en proportions (0 à 1), null si hors champ.
bool sceneItems(const QString &name, QJsonObject &out, QString &error);

// Rend la scène ou la source `name` seule en image (JPEG, `width` px de large au plus, sans agrandir).
// Pour une source (webcam, capture de jeu…), c'est son image propre, sans ce qui est posé dessus dans la scène.
// {image: "data:image/jpeg;base64,…", width, height, sourceWidth, sourceHeight}
bool screenshotSource(const QString &name, int width, QJsonObject &out, QString &error);

} // namespace peeko::obs
