#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QString>
#include <QStringList>

class AudioMeter;
class VerticalCapture;

// Lance peeko-engine et dialogue avec lui : une ligne JSON par message.
//   moteur → plugin (stdout du moteur) : {"type":"ready","url":…} ou {"id":n,"method":…,"params":{…}}
//   plugin → moteur (stdin du moteur)  : {"id":n,"result":…} / {"id":n,"error":…} ou {"event":…,"data":{…}}
// Le moteur écrit ses logs sur stderr : ils sont recopiés dans le log d'OBS.
class EngineBridge : public QObject {
	Q_OBJECT

public:
	explicit EngineBridge(QObject *parent = nullptr);
	~EngineBridge() override;

	void start();
	void stop();
	void sendEvent(const QString &name, const QJsonObject &data = {});
	void setVerticalCapture(VerticalCapture *vertical) { vertical_ = vertical; }
	void setAudioMeter(AudioMeter *meter) { meter_ = meter; }

signals:
	void ready(const QString &url);
	void failed(const QString &message);

private:
	struct Command {
		QString program;
		QStringList arguments;
		QString workingDirectory;
	};

	bool resolveCommand(Command &command, QString &error) const;
	void launch();
	void scheduleRestart(const QString &reason);
	void onStdout();
	void onStderr();
	void onFinished(int exitCode, QProcess::ExitStatus status);
	void onErrorOccurred(QProcess::ProcessError error);
	void handleLine(const QByteArray &line);
	void handleRequest(const QJsonObject &message);
	void sendMessage(const QJsonObject &message);

	QProcess *process_ = nullptr;
	VerticalCapture *vertical_ = nullptr;
	AudioMeter *meter_ = nullptr;
	QByteArray stdoutBuffer_;
	QByteArray stderrBuffer_;
	bool stopping_ = false;
	bool readySeen_ = false;
	int restarts_ = 0;
};
