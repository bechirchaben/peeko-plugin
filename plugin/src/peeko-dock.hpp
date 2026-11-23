#pragma once

#include <QString>
#include <QWidget>

#include <string>

class QLabel;
class QVBoxLayout;
class QCefWidget;
struct QCef;

// Onglet Peeko affiché dans OBS (menu Docks > Peeko) : l'interface web servie par le moteur.
class PeekoDock : public QWidget {
	Q_OBJECT

public:
	explicit PeekoDock(QWidget *parent = nullptr);

	// Affiche l'interface du moteur (appelé à chaque démarrage du moteur).
	void showEngineUi(const QString &url);
	// Message affiché à la place de l'interface (démarrage, erreur).
	void showMessage(const QString &message);

private:
	void createBrowserWhenReady(const std::string &url, int attemptsLeft);

	QVBoxLayout *layout_ = nullptr;
	QLabel *message_ = nullptr;
	QCefWidget *browser_ = nullptr;
	QCef *cef_ = nullptr;
	bool waitingForCef_ = false;
	std::string pendingUrl_;
};
