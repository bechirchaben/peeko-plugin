#include "peeko-dock.hpp"

#include "vendor/browser-panel.hpp"

#include <obs-module.h>
#include <plugin-support.h>

#include <QFormLayout>
#include <QLabel>
#include <QMetaObject>
#include <QTimer>
#include <QVBoxLayout>

namespace {

constexpr int kBrowserInitPollMs = 250;
constexpr int kBrowserInitAttempts = 120; // 30 s maximum
constexpr int kBrowserMinLines = 8;

QString moduleText(const char *key)
{
	return QString::fromUtf8(obs_module_text(key));
}

} // namespace

PeekoDock::PeekoDock(QWidget *parent) : QWidget(parent)
{
	auto *title = new QLabel(moduleText("Peeko.Title"), this);
	QFont titleFont = title->font();
	titleFont.setPointSizeF(titleFont.pointSizeF() * 1.4);
	titleFont.setBold(true);
	title->setFont(titleFont);

	auto *subtitle = new QLabel(moduleText("Peeko.Subtitle"), this);
	subtitle->setWordWrap(true);

	liveValue_ = new QLabel(this);
	replayValue_ = new QLabel(this);
	browserStatus_ = new QLabel(moduleText("Peeko.Browser.Pending"), this);

	auto *form = new QFormLayout();
	form->addRow(moduleText("Peeko.Live"), liveValue_);
	form->addRow(moduleText("Peeko.ReplayBuffer"), replayValue_);
	form->addRow(moduleText("Peeko.Browser"), browserStatus_);

	layout_ = new QVBoxLayout(this);
	layout_->addWidget(title);
	layout_->addWidget(subtitle);
	layout_->addLayout(form);
	layout_->addStretch(1);

	applyLiveState(false);
	applyReplayBufferState(false);
}

void PeekoDock::attachBrowser(const std::string &url)
{
	if (browser_ || cef_)
		return;

	cef_ = obs_browser_init_panel();
	if (!cef_) {
		obs_log(LOG_WARNING, "module obs-browser introuvable");
		browserStatus_->setText(moduleText("Peeko.Browser.Unavailable"));
		return;
	}

	// init_browser() renvoie false quand CEF n'était pas encore lancé : il démarre alors
	// en arrière-plan. On attend sans bloquer l'interface d'OBS (comme le fait OBS lui-même).
	cef_->init_browser();
	createBrowserWhenReady(url, kBrowserInitAttempts);
}

void PeekoDock::createBrowserWhenReady(const std::string &url, int attemptsLeft)
{
	if (!cef_->initialized()) {
		if (attemptsLeft <= 0) {
			obs_log(LOG_WARNING, "le navigateur intégré d'OBS n'a pas démarré à temps");
			browserStatus_->setText(moduleText("Peeko.Browser.Unavailable"));
			return;
		}
		QTimer::singleShot(kBrowserInitPollMs, this,
				   [this, url, attemptsLeft]() { createBrowserWhenReady(url, attemptsLeft - 1); });
		return;
	}

	QCefWidget *widget = cef_->create_widget(this, url);
	if (!widget) {
		obs_log(LOG_WARNING, "création de la vue web impossible");
		browserStatus_->setText(moduleText("Peeko.Browser.Unavailable"));
		return;
	}

	browser_ = widget;
	// Sans taille minimale, la vue web est écrasée à 0 dans un onglet peu haut.
	// Hauteur exprimée en lignes de texte pour suivre l'échelle d'affichage.
	widget->setMinimumHeight(fontMetrics().height() * kBrowserMinLines);
	// Le navigateur remplace l'espace vide en bas de l'onglet.
	delete layout_->takeAt(layout_->count() - 1);
	layout_->addWidget(widget, 1);
	widget->show();
	browserStatus_->setText(moduleText("Peeko.Browser.Ok"));
	obs_log(LOG_INFO, "navigateur intégré chargé : %s", url.c_str());
}

void PeekoDock::setLiveState(bool live)
{
	QMetaObject::invokeMethod(this, [this, live]() { applyLiveState(live); }, Qt::QueuedConnection);
}

void PeekoDock::setReplayBufferState(bool active)
{
	QMetaObject::invokeMethod(this, [this, active]() { applyReplayBufferState(active); }, Qt::QueuedConnection);
}

void PeekoDock::applyLiveState(bool live)
{
	liveValue_->setText(moduleText(live ? "Peeko.Live.On" : "Peeko.Live.Off"));
}

void PeekoDock::applyReplayBufferState(bool active)
{
	replayValue_->setText(moduleText(active ? "Peeko.ReplayBuffer.On" : "Peeko.ReplayBuffer.Off"));
}
