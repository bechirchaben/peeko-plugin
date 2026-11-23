#pragma once

#include <obs.h>

#include <QHash>
#include <QJsonObject>
#include <QObject>
#include <QString>

// Capture verticale de Peeko : un canevas 1080×1920 propre à Peeko, avec son encodeur et son Replay Buffer.
//  - Il suit la scène active d'OBS selon les réglages envoyés par le moteur (setConfig) :
//      « gameplay »   : la source caméra seule en haut, la source jeu seule en bas (pas de webcam en double) ;
//      « fullscreen » : toute la scène, sur fond flouté (blur_fit) ou recadrée au centre (center_crop) ;
//      « ignore »     : image noire.
//  - Le Replay Buffer garde les dernières minutes en mémoire vive. save() les écrit sur le disque ;
//    le chemin du fichier arrive ensuite par l'événement « verticalSaved ».
//  - Le canevas principal d'OBS, le stream et le Replay Buffer d'OBS ne sont pas modifiés.
class VerticalCapture : public QObject {
	Q_OBJECT

public:
	explicit VerticalCapture(QObject *parent = nullptr);
	~VerticalCapture() override;

	void setConfig(const QJsonObject &config);
	bool start(const QJsonObject &params, QJsonObject &result, QString &error);
	void stop();
	bool save(QString &error);
	bool active() const { return output_ != nullptr; }
	QJsonObject stats() const;

	// À appeler depuis les événements d'OBS (fil principal).
	void onSceneChanged();
	void onCollectionChanging();

signals:
	// Événements à transmettre au moteur : verticalSaved {path}, verticalStopped {code, error}.
	void event(const QString &name, const QJsonObject &data);

private:
	struct SceneConfig {
		QString layout = QStringLiteral("fullscreen");
		QString camera;
		QString game;
		double cameraShare = 0.4;
		QString fullscreenMode = QStringLiteral("blur_fit");
	};

	void applyLayout();
	void clearItems();
	bool addInput(const QString &name, obs_scene_t *mainScene, float y, float height);
	void addView(const QString &sceneName, bool blur, obs_bounds_type bounds);
	void place(obs_sceneitem_t *item, float y, float height, obs_bounds_type bounds);
	bool startOutput(const QJsonObject &params, QString &error);
	void teardown();

	static void onSavedSignal(void *data, calldata_t *cd);
	static void onStopSignal(void *data, calldata_t *cd);

	QHash<QString, SceneConfig> scenes_;
	obs_canvas_t *canvas_ = nullptr;
	obs_scene_t *scene_ = nullptr;
	obs_encoder_t *videoEncoder_ = nullptr;
	obs_encoder_t *audioEncoder_ = nullptr;
	obs_output_t *output_ = nullptr;
	QString encoderId_;
	QString directory_;
	int bufferSeconds_ = 0;
	bool stopping_ = false;
};
