#include "peeko-dock.hpp"

#include "vendor/browser-panel.hpp"

#include <obs-module.h>
#include <plugin-support.h>

#include <QFormLayout>
#include <QLabel>
#include <QMetaObject>
#include <QVBoxLayout>

namespace {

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

bool PeekoDock::attachBrowser(const std::string &url)
{
	if (browser_)
		return true;

	QCef *cef = obs_browser_init_panel();
	if (!cef || !cef->init_browser() || !cef->wait_for_browser_init()) {
		obs_log(LOG_WARNING, "navigateur intégré d'OBS indisponible");
		browserStatus_->setText(moduleText("Peeko.Browser.Unavailable"));
		return false;
	}

	QCefWidget *widget = cef->create_widget(this, url);
	if (!widget) {
		browserStatus_->setText(moduleText("Peeko.Browser.Unavailable"));
		return false;
	}

	browser_ = widget;
	// Le navigateur remplace l'espace vide en bas de l'onglet.
	layout_->takeAt(layout_->count() - 1);
	layout_->addWidget(widget, 1);
	browserStatus_->setText(moduleText("Peeko.Browser.Ok"));
	obs_log(LOG_INFO, "navigateur intégré chargé : %s", url.c_str());
	return true;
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
