package org.lockin.healer

import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.InputStream
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.tanh

/** Local inference for the experimental HLR1 byte language model. */
class HealerModel private constructor(
    val embeddingSize: Int,
    val hiddenSize: Int,
    private val embedding: FloatArray,
    private val inputWeights: FloatArray,
    private val recurrentWeights: FloatArray,
    private val gateBias: FloatArray,
    private val outputWeights: FloatArray,
    private val outputBias: FloatArray,
) {
    companion object {
        const val VOCABULARY_SIZE = 258
        const val BEGIN_TOKEN = 256
        const val END_TOKEN = 257
        const val MAX_PROMPT_BYTES = 2048
        const val MAX_NEW_TOKENS = 512
        private const val MAX_DIMENSION = 256
        private const val MAX_WEIGHT = 1000f
        private val MAGIC = byteArrayOf(72, 76, 82, 49) // HLR1

        /** Reads one checkpoint. The caller owns and closes [source]. */
        fun load(source: InputStream): HealerModel {
            val input = DataInputStream(BufferedInputStream(source))
            fun int32(): Int = Integer.reverseBytes(input.readInt())
            fun tensor(count: Int): FloatArray = FloatArray(count) {
                Float.fromBits(int32()).also { value ->
                    require(value.isFinite() && abs(value) <= MAX_WEIGHT) { "Invalid checkpoint weight" }
                }
            }

            try {
                val magic = ByteArray(MAGIC.size)
                input.readFully(magic)
                require(magic.contentEquals(MAGIC)) { "Invalid HLR1 checkpoint header" }
                val vocabulary = int32()
                val embeddingSize = int32()
                val hiddenSize = int32()
                val reserved = int32()
                require(vocabulary == VOCABULARY_SIZE && reserved == 0) { "Unsupported HLR1 checkpoint format" }
                require(embeddingSize in 1..MAX_DIMENSION && hiddenSize in 1..MAX_DIMENSION) {
                    "HLR1 checkpoint dimensions are out of range"
                }
                val gates = 3 * hiddenSize
                val model = HealerModel(
                    embeddingSize, hiddenSize,
                    tensor(vocabulary * embeddingSize), tensor(embeddingSize * gates),
                    tensor(hiddenSize * gates), tensor(gates),
                    tensor(hiddenSize * vocabulary), tensor(vocabulary),
                )
                require(input.read() == -1) { "Unexpected trailing data in HLR1 checkpoint" }
                return model
            } catch (error: EOFException) {
                throw IllegalArgumentException("Truncated HLR1 checkpoint", error)
            }
        }
    }

    /** Computes the raw next-token prediction, including either reserved token. */
    fun nextToken(prompt: String): Int = prime(prompt).bestToken()

    /** Greedy output bytes, stopping before either reserved token. */
    fun generateBytes(prompt: String, maxNewTokens: Int = 96): ByteArray {
        require(maxNewTokens in 0..MAX_NEW_TOKENS) { "Generation limit is out of range" }
        val state = prime(prompt)
        val output = ByteArray(maxNewTokens)
        var size = 0
        while (size < maxNewTokens) {
            val token = state.bestToken()
            if (token == BEGIN_TOKEN || token == END_TOKEN) break
            output[size++] = token.toByte()
            state.step(token)
        }
        return output.copyOf(size)
    }

    /** Returns generated text, replacing any incomplete or invalid UTF-8 sequence. */
    fun generate(prompt: String, maxNewTokens: Int = 96): String =
        generateBytes(prompt, maxNewTokens).toString(Charsets.UTF_8)

    private fun prime(prompt: String): State {
        require(prompt.length <= MAX_PROMPT_BYTES) { "Prompt is too long" }
        val bytes = prompt.toByteArray(Charsets.UTF_8)
        require(bytes.size <= MAX_PROMPT_BYTES) { "Prompt is too long in UTF-8" }
        return State().also { state ->
            state.step(BEGIN_TOKEN)
            for (byte in bytes) state.step(byte.toInt() and 0xff)
        }
    }

    private inner class State {
        private val gateCount = 3 * hiddenSize
        private val twoGates = 2 * hiddenSize
        private val hidden = FloatArray(hiddenSize)
        private val update = FloatArray(hiddenSize)
        private val resetHidden = FloatArray(hiddenSize)
        private val inputGates = FloatArray(gateCount)
        private val previousGates = FloatArray(twoGates)
        private val candidate = FloatArray(hiddenSize)
        private val logits = FloatArray(VOCABULARY_SIZE)

        fun step(token: Int) {
            inputGates.fill(0f)
            val embeddingOffset = token * embeddingSize
            for (row in 0 until embeddingSize) {
                val value = embedding[embeddingOffset + row]
                val offset = row * gateCount
                for (col in 0 until gateCount) inputGates[col] += value * inputWeights[offset + col]
            }
            for (col in 0 until gateCount) inputGates[col] += gateBias[col]

            previousGates.fill(0f)
            for (row in 0 until hiddenSize) {
                val value = hidden[row]
                val offset = row * gateCount
                for (col in 0 until twoGates) previousGates[col] += value * recurrentWeights[offset + col]
            }
            for (index in 0 until hiddenSize) {
                update[index] = sigmoid(inputGates[index] + previousGates[index])
                val resetIndex = hiddenSize + index
                val reset = sigmoid(inputGates[resetIndex] + previousGates[resetIndex])
                resetHidden[index] = reset * hidden[index]
            }

            candidate.fill(0f)
            for (row in 0 until hiddenSize) {
                val offset = row * gateCount + twoGates
                val value = resetHidden[row]
                for (col in 0 until hiddenSize) candidate[col] += value * recurrentWeights[offset + col]
            }
            for (index in 0 until hiddenSize) {
                val proposed = tanh((inputGates[twoGates + index] + candidate[index]).toDouble()).toFloat()
                val previous = hidden[index]
                hidden[index] = previous + update[index] * (proposed - previous)
            }
        }

        fun bestToken(): Int {
            logits.fill(0f)
            for (row in 0 until hiddenSize) {
                val offset = row * VOCABULARY_SIZE
                val value = hidden[row]
                for (col in logits.indices) logits[col] += value * outputWeights[offset + col]
            }
            var best = 0
            for (token in logits.indices) {
                logits[token] += outputBias[token]
                if (logits[token] > logits[best]) best = token
            }
            return best
        }
    }

    private fun sigmoid(value: Float): Float {
        val magnitude = exp(-abs(value).toDouble())
        return if (value >= 0f) (1.0 / (1.0 + magnitude)).toFloat()
        else (magnitude / (1.0 + magnitude)).toFloat()
    }
}
