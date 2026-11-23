#include "peeko-dock.hpp"

#include "vendor/browser-panel.hpp"

#include <obs-module.h>
#include <plugin-support.h>

#include <QLabel>
#include <QTimer>
#include <QVBoxLayout>

namespace {

constexpr int kBrowserInitPollMs = 250;
constexpr int kBrowserInitAttempts = 120; // 30 s maximum
constexpr int kBrowserMinLines = 12;

} // namespace

PeekoDock::PeekoDock(QWidget *parent) : QWidget(parent)
{
	message_ = new QLabel(QString::fromUtf8(obs_module_text("Peeko.Starting")), this);
	message_->setWordWrap(true);
	message_->setAlignment(Qt::AlignCenter);

	layout_ = new QVBoxLayout(this);
	layout_->setContentsMargins(0, 0, 0, 0);
	layout_->addWidget(message_, 1);
}

void PeekoDock::showMessage(const QString &message)
{
	message_->setText(message);
	message_->show();
	if (browser_)
		browser_->hide();
}

void PeekoDock::showEngineUi(const QString &url)
{
	pendingUrl_ = url.toStdString();

	if (browser_) {
		browser_->setURL(pendingUrl_);
		browser_->show();
		message_->hide();
		return;
	}
	if (waitingForCef_)
		return; // l'URL la plus récente sera utilisée quand CEF sera prêt

	if (!cef_)
		cef_ = obs_browser_init_panel();
	if (!cef_) {
		obs_log(LOG_WARNING, "module obs-browser introuvable");
		showMessage(QString::fromUtf8(obs_module_text("Peeko.Browser.Unavailable")));
		return;
	}
	// init_browser() renvoie false quand CEF n'était pas encore lancé : il démarre alors
	// en arrière-plan. On attend sans bloquer l'interface d'OBS (comme le fait OBS lui-même).
	cef_->init_browser();
	waitingForCef_ = true;
	createBrowserWhenReady(pendingUrl_, kBrowserInitAttempts);
}

void PeekoDock::createBrowserWhenReady(const std::string &url, int attemptsLeft)
{
	if (!cef_->initialized()) {
		if (attemptsLeft <= 0) {
			waitingForCef_ = false;
			obs_log(LOG_WARNING, "le navigateur intégré d'OBS n'a pas démarré à temps");
			showMessage(QString::fromUtf8(obs_module_text("Peeko.Browser.Unavailable")));
			return;
		}
		QTimer::singleShot(kBrowserInitPollMs, this,
				   [this, attemptsLeft]() { createBrowserWhenReady(pendingUrl_, attemptsLeft - 1); });
		return;
	}

	waitingForCef_ = false;
	browser_ = cef_->create_widget(this, url);
	if (!browser_) {
		obs_log(LOG_WARNING, "création de la vue web impossible");
		showMessage(QString::fromUtf8(obs_module_text("Peeko.Browser.Unavailable")));
		return;
	}
	// Sans taille minimale, la vue web est écrasée à 0 dans un onglet peu haut.
	// Hauteur exprimée en lignes de texte pour suivre l'échelle d'affichage.
	browser_->setMinimumHeight(fontMetrics().height() * kBrowserMinLines);
	layout_->addWidget(browser_, 1);
	browser_->show();
	message_->hide();
	obs_log(LOG_INFO, "interface Peeko affichée dans l'onglet");
}
