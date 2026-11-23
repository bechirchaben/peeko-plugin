#include "audio-meter.hpp"

#include <obs-module.h>
#include <plugin-support.h>

#include <QDateTime>
#include <QMetaObject>

#include <algorithm>
#include <cmath>

namespace {

constexpr double kSilenceDb = -100.0;
constexpr uint32_t kPcmRate = 16000;

double toDb(double amplitude)
{
	return amplitude > 1e-5 ? std::max(kSilenceDb, 20.0 * std::log10(amplitude)) : kSilenceDb;
}

} // namespace

AudioMeter::AudioMeter(QObject *parent) : QObject(parent) {}

AudioMeter::~AudioMeter()
{
	detach();
}

bool AudioMeter::setSource(const QString &name, bool withPcm, QString &error)
{
	{
		std::lock_guard<std::mutex> lock(mutex_);
		withPcm_ = withPcm;
	}
	if (name == name_ && (name.isEmpty() || source_))
		return true;
	detach();
	if (name.isEmpty())
		return true;

	obs_source_t *source = obs_get_source_by_name(name.toUtf8().constData());
	if (!source) {
		error = QStringLiteral("Source audio introuvable : %1").arg(name);
		return false;
	}
	if (!(obs_source_get_output_flags(source) & OBS_SOURCE_AUDIO)) {
		obs_source_release(source);
		error = QStringLiteral("« %1 » n'a pas de son").arg(name);
		return false;
	}
	struct obs_audio_info info = {};
	if (obs_get_audio_info(&info)) {
		sampleRate_ = info.samples_per_sec;
		channels_ = audio_output_get_channels(obs_get_audio());
	}
	{
		std::lock_guard<std::mutex> lock(mutex_);
		sumSquares_ = 0.0;
		samples_ = 0;
		peak_ = 0.0f;
		frames_ = 0;
		pcm_.clear();
		pcmSum_ = 0.0;
		pcmCount_ = 0;
		pcmPhase_ = 0;
	}
	obs_source_add_audio_capture_callback(source, onAudio, this);
	source_ = obs_source_get_weak_source(source);
	name_ = name;
	obs_source_release(source);
	obs_log(LOG_INFO, "mesure du micro : %s", name.toUtf8().constData());
	return true;
}

void AudioMeter::detach()
{
	if (source_) {
		obs_source_t *source = obs_weak_source_get_source(source_);
		if (source) {
			obs_source_remove_audio_capture_callback(source, onAudio, this);
			obs_source_release(source);
		}
		obs_weak_source_release(source_);
		source_ = nullptr;
	}
	name_.clear();
}

void AudioMeter::onAudio(void *param, obs_source_t *, const struct audio_data *audio, bool muted)
{
	auto *self = static_cast<AudioMeter *>(param);
	double rmsDb = 0.0;
	double peakDb = 0.0;
	QByteArray pcm;
	{
		std::lock_guard<std::mutex> lock(self->mutex_);
		const size_t channels = std::min<size_t>(self->channels_, MAX_AV_PLANES);
		for (size_t channel = 0; channel < channels; ++channel) {
			const auto *samples = reinterpret_cast<const float *>(audio->data[channel]);
			if (!samples)
				continue;
			for (uint32_t i = 0; i < audio->frames; ++i) {
				const float value = muted ? 0.0f : samples[i];
				self->sumSquares_ += double(value) * double(value);
				self->peak_ = std::max(self->peak_, std::fabs(value));
			}
			self->samples_ += audio->frames;
		}
		if (self->withPcm_ && channels > 0)
			self->appendPcm(audio, channels, muted);
		self->frames_ += audio->frames;
		if (self->frames_ < self->sampleRate_ / 4 || self->samples_ == 0)
			return;
		rmsDb = toDb(std::sqrt(self->sumSquares_ / double(self->samples_)));
		peakDb = toDb(self->peak_);
		self->sumSquares_ = 0.0;
		self->samples_ = 0;
		self->peak_ = 0.0f;
		self->frames_ = 0;
		pcm.swap(self->pcm_);
	}
	const double time = double(QDateTime::currentMSecsSinceEpoch()) / 1000.0;
	QMetaObject::invokeMethod(
		self, [self, time, rmsDb, peakDb, pcm]() { emit self->level(time, rmsDb, peakDb, pcm); },
		Qt::QueuedConnection);
}

// Appelé sous mutex_. Mono = moyenne des canaux ; chaque échantillon 16 kHz = moyenne de son intervalle.
void AudioMeter::appendPcm(const struct audio_data *audio, size_t channels, bool muted)
{
	for (uint32_t i = 0; i < audio->frames; ++i) {
		float mono = 0.0f;
		if (!muted) {
			for (size_t channel = 0; channel < channels; ++channel) {
				const auto *samples = reinterpret_cast<const float *>(audio->data[channel]);
				if (samples)
					mono += samples[i];
			}
			mono /= float(channels);
		}
		pcmSum_ += mono;
		++pcmCount_;
		pcmPhase_ += kPcmRate;
		if (pcmPhase_ < sampleRate_)
			continue;
		pcmPhase_ -= sampleRate_;
		const double value = std::clamp(pcmSum_ / double(pcmCount_), -1.0, 1.0);
		const auto sample = static_cast<int16_t>(std::lround(value * 32767.0));
		pcm_.append(static_cast<char>(sample & 0xff));
		pcm_.append(static_cast<char>((sample >> 8) & 0xff));
		pcmSum_ = 0.0;
		pcmCount_ = 0;
	}
}
