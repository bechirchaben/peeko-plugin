#pragma once

#include <obs.h>

#include <QByteArray>
#include <QObject>
#include <QString>

#include <mutex>

// Mesure le niveau sonore d'une source audio d'OBS (le micro du streamer), 4 fois par seconde.
// Sur demande, fournit aussi le son en 16 kHz mono 16 bits (commande vocale « Peeko clip »).
// Les échantillons arrivent sur le fil audio d'OBS ; le résultat est émis sur le fil principal.
class AudioMeter : public QObject {
	Q_OBJECT

public:
	explicit AudioMeter(QObject *parent = nullptr);
	~AudioMeter() override;

	// Nom vide : arrête la mesure. withPcm : joindre le son 16 kHz à chaque mesure.
	bool setSource(const QString &name, bool withPcm, QString &error);
	QString sourceName() const { return name_; }

signals:
	// Niveau moyen (RMS) et crête sur le dernier quart de seconde, en dBFS (-100 = silence).
	// pcm : le même quart de seconde en 16 kHz mono, entiers 16 bits (vide si non demandé).
	void level(double time, double rmsDb, double peakDb, const QByteArray &pcm);

private:
	static void onAudio(void *param, obs_source_t *source, const struct audio_data *audio, bool muted);
	void detach();
	void appendPcm(const struct audio_data *audio, size_t channels, bool muted);

	obs_weak_source_t *source_ = nullptr;
	QString name_;
	uint32_t sampleRate_ = 48000;
	size_t channels_ = 2;

	std::mutex mutex_;
	double sumSquares_ = 0.0;
	uint64_t samples_ = 0;
	float peak_ = 0.0f;
	uint32_t frames_ = 0;

	// Rééchantillonnage vers 16 kHz (moyenne des échantillons de chaque intervalle).
	bool withPcm_ = false;
	QByteArray pcm_;
	double pcmSum_ = 0.0;
	uint32_t pcmCount_ = 0;
	uint64_t pcmPhase_ = 0;
};
