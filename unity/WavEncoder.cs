using System;
using System.IO;
using System.Text;
using UnityEngine;

namespace Hireverse
{
    public static class WavEncoder
    {
        // PCM16 RIFF/WAVE; sampleFrames excludes unused tail of the microphone buffer.
        public static byte[] Encode(AudioClip clip, int sampleFrames)
        {
            if (clip == null || sampleFrames <= 0 || sampleFrames > clip.samples)
                throw new ArgumentException("The recording contains no usable samples.");
            var samples = new float[sampleFrames * clip.channels];
            if (!clip.GetData(samples, 0)) throw new InvalidOperationException("Cannot read audio samples.");
            using (var stream = new MemoryStream())
            using (var writer = new BinaryWriter(stream))
            {
                int byteCount = samples.Length * 2;
                writer.Write(Encoding.ASCII.GetBytes("RIFF"));
                writer.Write(36 + byteCount);
                writer.Write(Encoding.ASCII.GetBytes("WAVEfmt "));
                writer.Write(16);
                writer.Write((short)1);
                writer.Write((short)clip.channels);
                writer.Write(clip.frequency);
                writer.Write(clip.frequency * clip.channels * 2);
                writer.Write((short)(clip.channels * 2));
                writer.Write((short)16);
                writer.Write(Encoding.ASCII.GetBytes("data"));
                writer.Write(byteCount);
                foreach (float sample in samples)
                    writer.Write((short)Mathf.RoundToInt(Mathf.Clamp(sample, -1f, 1f) * 32767f));
                return stream.ToArray();
            }
        }
    }
}
