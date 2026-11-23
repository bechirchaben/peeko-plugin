#pragma once

#include <QWidget>

#include <string>

class QLabel;
class QVBoxLayout;

// Onglet Peeko affiché dans OBS (menu Docks > Peeko).
class PeekoDock : public QWidget {
	Q_OBJECT

public:
	explicit PeekoDock(QWidget *parent = nullptr);

	// Appelables depuis n'importe quel thread : la mise à jour est faite sur le thread UI.
	void setLiveState(bool live);
	void setReplayBufferState(bool active);

	// À appeler sur le thread UI, une fois obs-browser chargé (après FINISHED_LOADING).
	// Retourne false si le navigateur intégré d'OBS n'est pas disponible.
	bool attachBrowser(const std::string &url);

private:
	void applyLiveState(bool live);
	void applyReplayBufferState(bool active);

	QVBoxLayout *layout_ = nullptr;
	QLabel *liveValue_ = nullptr;
	QLabel *replayValue_ = nullptr;
	QLabel *browserStatus_ = nullptr;
	QWidget *browser_ = nullptr;
};
