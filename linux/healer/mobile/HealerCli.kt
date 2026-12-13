package org.lockin.healer

import java.io.File
import java.io.IOException
import kotlin.system.exitProcess

/** Desktop parity tool. Android callers can use HealerModel directly. */
fun main(args: Array<String>) {
    val next = args.firstOrNull() == "--next"
    val positional = if (next) args.drop(1) else args.asList()
    if (positional.size !in 2..3 || (next && positional.size != 2)) {
        System.err.println("Usage: healer [--next] <checkpoint.hlr> <prompt> [max-new-tokens]")
        exitProcess(2)
    }
    try {
        val model = File(positional[0]).inputStream().use(HealerModel::load)
        if (next) {
            println(model.nextToken(positional[1]))
        } else {
            val maxNewTokens = positional.getOrNull(2)?.toInt() ?: 96
            println(model.generate(positional[1], maxNewTokens))
        }
    } catch (error: IllegalArgumentException) {
        System.err.println(error.message ?: "Could not run Healer")
        exitProcess(1)
    } catch (_: IOException) {
        System.err.println("Could not read the Healer checkpoint")
        exitProcess(1)
    }
}
