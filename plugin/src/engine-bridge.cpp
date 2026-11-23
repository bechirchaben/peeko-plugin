#include "engine-bridge.hpp"

#include "audio-meter.hpp"
#include "obs-api.hpp"
#include "vertical-capture.hpp"

#include <obs-module.h>
#include <plugin-support.h>
#include <util/platform.h>

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QProcessEnvironment>
#include <QTimer>

#ifdef _WIN32
#include <windows.h>
#endif

namespace {

constexpr int kMaxRestarts = 3;
constexpr int kRestartDelayMs = 2000;
constexpr int kStopTimeoutMs = 3000;
constexpr int kMaxLoggedLine = 500;

QString moduleConfigPath(const char *file)
{
	char *path = obs_module_config_path(file);
	QString result = path ? QString::fromUtf8(path) : QString();
	bfree(path);
	return result;
}

void logEngineLine(const QByteArray &raw)
{
	const QByteArray line = raw.trimmed().left(kMaxLoggedLine);
	if (line.isEmpty())
		return;
	int level = LOG_INFO;
	if (line.startsWith("WARNING"))
		level = LOG_WARNING;
	else if (line.startsWith("ERROR") || line.startsWith("CRITICAL") || line.startsWith("Traceback"))
		level = LOG_ERROR;
	obs_log(level, "[engine] %s", line.constData());
}

} // namespace

EngineBridge::EngineBridge(QObject *parent) : QObject(parent) {}

EngineBridge::~EngineBridge()
{
	stop();
}

// Ordre de recherche du moteur :
//  1. plugin_config/peeko/dev.json  {"engine_command": ["…python.exe", "-m", "peeko_engine"], "engine_cwd": "…"}
//     (écrit par plugin/install-dev.ps1 pour développer sans empaqueter)
//  2. <dossier de peeko.dll>/engine/peeko-engine.exe (version installée)
bool EngineBridge::resolveCommand(Command &command, QString &error) const
{
	const QString devConfig = moduleConfigPath("dev.json");
	if (QFileInfo::exists(devConfig)) {
		QFile file(devConfig);
		if (!file.open(QIODevice::ReadOnly)) {
			error = QStringLiteral("dev.json illisible");
			return false;
		}
		const QJsonObject json = QJsonDocument::fromJson(file.readAll()).object();
		const QJsonArray parts = json.value("engine_command").toArray();
		if (parts.isEmpty()) {
			error = QStringLiteral("dev.json : « engine_command » manquant");
			return false;
		}
		command.program = parts.first().toString();
		for (qsizetype i = 1; i < parts.size(); ++i)
			command.arguments << parts.at(i).toString();
		command.workingDirectory = json.value("engine_cwd").toString();
		obs_log(LOG_INFO, "moteur en mode développement (%s)", devConfig.toUtf8().constData());
		return true;
	}

	const QString moduleBinary = QString::fromUtf8(obs_get_module_binary_path(obs_current_module()));
	const QString packaged = QFileInfo(moduleBinary).absoluteDir().filePath("engine/peeko-engine.exe");
	if (QFileInfo::exists(packaged)) {
		command.program = packaged;
		command.workingDirectory = QFileInfo(packaged).absolutePath();
		return true;
	}

	error = QStringLiteral("Moteur Peeko introuvable (%1)").arg(QDir::toNativeSeparators(packaged));
	return false;
}

void EngineBridge::start()
{
	stopping_ = false;
	restarts_ = 0;
	launch();
}

void EngineBridge::launch()
{
	Command command;
	QString error;
	if (!resolveCommand(command, error)) {
		obs_log(LOG_ERROR, "%s", error.toUtf8().constData());
		emit failed(error);
		return;
	}

	const QString configDir = moduleConfigPath("");
	os_mkdirs(configDir.toUtf8().constData());

	QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
	env.insert("PEEKO_BRIDGE", "stdio");
	env.insert("PEEKO_CONFIG_DIR", QDir::toNativeSeparators(configDir));
	env.insert("PYTHONUNBUFFERED", "1");
	env.insert("PYTHONIOENCODING", "utf-8");
	env.insert("PYTHONUTF8", "1");

	delete process_;
	process_ = new QProcess(this);
	process_->setProcessEnvironment(env);
	process_->setProgram(command.program);
	process_->setArguments(command.arguments);
	if (!command.workingDirectory.isEmpty())
		process_->setWorkingDirectory(command.workingDirectory);
#ifdef _WIN32
	// Pas de fenêtre de console qui s'ouvre à côté d'OBS.
	process_->setCreateProcessArgumentsModifier(
		[](QProcess::CreateProcessArguments *args) { args->flags |= CREATE_NO_WINDOW; });
#endif

	connect(process_, &QProcess::readyReadStandardOutput, this, &EngineBridge::onStdout);
	connect(process_, &QProcess::readyReadStandardError, this, &EngineBridge::onStderr);
	connect(process_, &QProcess::finished, this, &EngineBridge::onFinished);
	connect(process_, &QProcess::errorOccurred, this, &EngineBridge::onErrorOccurred);

	stdoutBuffer_.clear();
	stderrBuffer_.clear();
	readySeen_ = false;
	obs_log(LOG_INFO, "lancement du moteur : %s", command.program.toUtf8().constData());
	process_->start();
}

void EngineBridge::stop()
{
	stopping_ = true;
	if (!process_ || process_->state() == QProcess::NotRunning)
		return;
	// Fermer stdin : le moteur comprend qu'OBS se ferme et s'arrête proprement.
	process_->closeWriteChannel();
	if (!process_->waitForFinished(kStopTimeoutMs)) {
		obs_log(LOG_WARNING, "le moteur ne s'arrête pas, arrêt forcé");
		process_->kill();
		process_->waitForFinished(1000);
	}
}

void EngineBridge::scheduleRestart(const QString &reason)
{
	if (stopping_)
		return;
	if (restarts_ >= kMaxRestarts) {
		obs_log(LOG_ERROR, "moteur arrêté définitivement : %s", reason.toUtf8().constData());
		emit failed(reason);
		return;
	}
	++restarts_;
	obs_log(LOG_WARNING, "%s — redémarrage %d/%d", reason.toUtf8().constData(), restarts_, kMaxRestarts);
	emit failed(reason + QStringLiteral(" — redémarrage…"));
	QTimer::singleShot(kRestartDelayMs, this, [this]() {
		if (!stopping_)
			launch();
	});
}

void EngineBridge::onFinished(int exitCode, QProcess::ExitStatus status)
{
	onStderr(); // derniers logs (souvent la cause de l'arrêt)
	if (!stderrBuffer_.isEmpty())
		logEngineLine(stderrBuffer_);
	if (stopping_) {
		obs_log(LOG_INFO, "moteur arrêté");
		return;
	}
	scheduleRestart(status == QProcess::CrashExit
				? QStringLiteral("Le moteur Peeko a planté")
				: QStringLiteral("Le moteur Peeko s'est arrêté (code %1)").arg(exitCode));
}

void EngineBridge::onErrorOccurred(QProcess::ProcessError error)
{
	if (error == QProcess::FailedToStart) {
		const QString message = QStringLiteral("Impossible de lancer le moteur Peeko : %1").arg(process_->errorString());
		obs_log(LOG_ERROR, "%s", message.toUtf8().constData());
		stopping_ = true; // inutile de réessayer : le programme est introuvable
		emit failed(message);
	}
}

void EngineBridge::onStderr()
{
	stderrBuffer_ += process_->readAllStandardError();
	qsizetype newline;
	while ((newline = stderrBuffer_.indexOf('\n')) >= 0) {
		logEngineLine(stderrBuffer_.left(newline));
		stderrBuffer_.remove(0, newline + 1);
	}
}

void EngineBridge::onStdout()
{
	stdoutBuffer_ += process_->readAllStandardOutput();
	qsizetype newline;
	while ((newline = stdoutBuffer_.indexOf('\n')) >= 0) {
		const QByteArray line = stdoutBuffer_.left(newline).trimmed();
		stdoutBuffer_.remove(0, newline + 1);
		if (!line.isEmpty())
			handleLine(line);
	}
}

void EngineBridge::handleLine(const QByteArray &line)
{
	QJsonParseError parseError;
	const QJsonDocument doc = QJsonDocument::fromJson(line, &parseError);
	if (!doc.isObject()) {
		obs_log(LOG_WARNING, "message illisible du moteur : %s", line.left(200).constData());
		return;
	}
	const QJsonObject message = doc.object();
	if (message.value("type").toString() == "ready") {
		readySeen_ = true;
		restarts_ = 0;
		obs_log(LOG_INFO, "moteur prêt (version %s)", message.value("version").toString().toUtf8().constData());
		emit ready(message.value("url").toString());
	} else if (message.contains("method")) {
		handleRequest(message);
	}
}

void EngineBridge::handleRequest(const QJsonObject &message)
{
	const QString method = message.value("method").toString();
	const QJsonObject params = message.value("params").toObject();
	QJsonObject reply{{"id", message.value("id")}};
	QString error;

	if (method == "getStatus") {
		QJsonObject status = peeko::obs::status();
		if (vertical_)
			status["vertical"] = vertical_->stats();
		reply["result"] = status;
	} else if (method == "getAudioSources") {
		reply["result"] = peeko::obs::audioSources();
	} else if (method == "setAudioMeter") {
		if (!meter_)
			error = QStringLiteral("Mesure du micro indisponible");
		else if (meter_->setSource(params.value("source").toString(), params.value("pcm").toBool(), error))
			reply["result"] = QJsonObject{{"source", meter_->sourceName()}};
	} else if (method.endsWith("Vertical") && !vertical_) {
		error = QStringLiteral("Capture verticale indisponible");
	} else if (method == "setVerticalConfig") {
		vertical_->setConfig(params);
		reply["result"] = QJsonObject{{"ok", true}};
	} else if (method == "startVertical") {
		QJsonObject result;
		if (vertical_->start(params, result, error))
			reply["result"] = result;
	} else if (method == "stopVertical") {
		vertical_->stop();
		reply["result"] = vertical_->stats();
	} else if (method == "saveVertical") {
		if (vertical_->save(error))
			reply["result"] = QJsonObject{{"ok", true}};
	} else if (method == "getScenes") {
		reply["result"] = peeko::obs::sceneList();
	} else if (method == "getSceneItems") {
		QJsonObject result;
		if (peeko::obs::sceneItems(params.value("name").toString(), result, error))
			reply["result"] = result;
	} else if (method == "screenshotSource") {
		QJsonObject result;
		if (peeko::obs::screenshotSource(params.value("name").toString(), params.value("width").toInt(960), result,
						 error))
			reply["result"] = result;
	} else {
		error = QStringLiteral("Méthode inconnue : %1").arg(method);
	}

	if (!error.isEmpty())
		reply["error"] = error;
	sendMessage(reply);
}

void EngineBridge::sendEvent(const QString &name, const QJsonObject &data)
{
	if (readySeen_)
		sendMessage(QJsonObject{{"event", name}, {"data", data}});
}

void EngineBridge::sendMessage(const QJsonObject &message)
{
	if (!process_ || process_->state() != QProcess::Running)
		return;
	process_->write(QJsonDocument(message).toJson(QJsonDocument::Compact) + '\n');
}
