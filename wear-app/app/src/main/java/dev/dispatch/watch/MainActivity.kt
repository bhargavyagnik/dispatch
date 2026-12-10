package dev.dispatch.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.*
import androidx.wear.compose.material.*
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel

private val lime = Color(0xFFC1FA71)
private val muted = Color(0xFFBAC1C8)
private val auto = Agent("auto","Auto","#C1FA71")

class MainActivity : ComponentActivity() {
    private val prefs by lazy { getSharedPreferences("dispatch",MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme { Dispatch() } }
    }

    @Composable private fun Dispatch() {
        var agents by remember { mutableStateOf(listOf(auto)) }
        var selected by rememberSaveable { mutableStateOf("auto") }
        var id by remember { mutableStateOf(prefs.getString("active",null)) }
        var task by remember { mutableStateOf<Task?>(null) }
        var event by remember { mutableStateOf("") }
        var error by remember { mutableStateOf("") }
        var sending by remember { mutableStateOf(false) }
        val scope = rememberCoroutineScope()
        val done = task?.done == true
        LaunchedEffect(Unit) {
            while (isActive) {
                try { agents = listOf(auto) + DispatchApi.agents() }
                catch (e: Exception) { if (!Config.ready) error = "Configure the watch and reinstall" }
                delay(30000)
            }
        }
        LaunchedEffect(id,done) {
            if (id != null && !done) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        LaunchedEffect(id) {
            val active = id ?: return@LaunchedEffect
            val signals = Channel<Unit>(Channel.CONFLATED)
            val socket = launch { runCatching { DispatchApi.listen(active) { signals.trySend(Unit) } } }
            try {
                while (isActive) {
                    try {
                        val updated = DispatchApi.poll(active)
                        task = updated
                        error = ""
                        if (updated.done) {
                            if (prefs.getString("buzzed",null) != active) {
                                prefs.edit().putString("buzzed",active).apply()
                                getSystemService(Vibrator::class.java).vibrate(
                                    VibrationEffect.createWaveform(longArrayOf(0,120,80,120),-1))
                            }
                            break
                        }
                        runCatching { DispatchApi.latest(active) }.onSuccess { event = it }
                    } catch (e: Exception) { error = "Reconnecting…" }
                    withTimeoutOrNull(2000) { signals.receive() }
                }
            } finally { socket.cancel() }
        }
        val chosen = agents.find { it.slug == selected } ?: auto
        fun submit(text: String, target: String = chosen.slug) {
            if (sending || id != null || text.isBlank()) return
            sending = true
            error = ""
            scope.launch {
                try {
                    val created = DispatchApi.send(text,target)
                    prefs.edit().putString("active",created.id).apply()
                    task = created
                    id = created.id
                } catch (e: Exception) { error = e.message?.take(72) ?: "Check connection and retry" }
                finally { sending = false }
            }
        }
        val speech = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val text = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
            if (result.resultCode == Activity.RESULT_OK && !text.isNullOrBlank()) submit(text)
            else error = "No speech captured. Try again."
        }
        key(id,done) {
            Column(Modifier.fillMaxSize().background(Color.Black).verticalScroll(rememberScrollState())
                .padding(horizontal=20.dp,vertical=24.dp),horizontalAlignment=Alignment.CenterHorizontally,
                verticalArrangement=Arrangement.spacedBy(6.dp)) {
                if (id == null) {
                    val tint = Color(android.graphics.Color.parseColor(chosen.color))
                    Pill(chosen.name.uppercase()+"  ›",tint,110) {
                        selected = agents[(agents.indexOf(chosen)+1)%agents.size].slug
                    }
                    Button(onClick={
                        try {
                            speech.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                                .putExtra(RecognizerIntent.EXTRA_PROMPT,"Speak a task"))
                        } catch (e: Exception) { error = "Voice unavailable. Tap a shortcut." }
                    },enabled=!sending,modifier=Modifier.size(62.dp).semantics { contentDescription="Speak a task" },
                        colors=ButtonDefaults.buttonColors(backgroundColor=lime)) {
                        Canvas(Modifier.size(30.dp)) {
                            val u = size.width/30
                            drawRoundRect(Color.Black,Offset(11*u,2*u),Size(8*u,16*u),CornerRadius(4*u))
                            drawArc(Color.Black,0f,180f,false,Offset(6*u,5*u),Size(18*u,18*u),style=Stroke(2*u,cap=StrokeCap.Round))
                            drawLine(Color.Black,Offset(15*u,23*u),Offset(15*u,28*u),2*u)
                        }
                    }
                    if (sending) Label("Sending…",lime)
                    if (error.isNotEmpty()) Label(error,Color(0xFFFFAA89))
                    Pill("Muse: check prod logs",Color(0xFFBC9BFF)) { submit("Muse, check the prod logs and tell me the top error.","auto") }
                    Pill("Claude: fix failing test",Color(0xFFFF996F)) { submit("Claude, fix the failing test in demo_repo. Run python3 -m unittest and leave the diff uncommitted.","auto") }
                } else {
                    val current = task
                    val badge = agents.find { it.slug == current?.agent }
                    Label((badge?.name ?: current?.agent ?: "Auto").uppercase(),Color(android.graphics.Color.parseColor(badge?.color ?: auto.color)),15)
                    if (current?.simulated == true) Label("SIMULATED",Color(0xFFFFCA65),13)
                    if (done) {
                        Label(if (current?.status=="failed") "Failed" else "Completed",if (current?.status=="failed") Color.Red else lime,16)
                        Label(current?.summary.orEmpty().removePrefix("[SIM] "),Color.White,18)
                    } else {
                        val pulse = rememberInfiniteTransition(label="progress")
                        val opacity by pulse.animateFloat(.45f,1f,infiniteRepeatable(tween(700),RepeatMode.Reverse),label="status")
                        Text(current?.status?.uppercase() ?: "SYNCING",Modifier.alpha(opacity),color=lime,fontWeight=FontWeight.Bold)
                        Label(current?.text.orEmpty(),Color.White,17)
                        if (event.isNotBlank()) Label(event.take(180),muted,14)
                        if (error.isNotBlank()) Label(error,muted)
                    }
                    Pill(if (done) "Done" else "Back to mic",lime,112) {
                        prefs.edit().remove("active").apply()
                        id=null; task=null; event=""; error=""
                    }
                }
            }
        }
    }
}

@Composable private fun Label(value:String,tint:Color,size:Int=15) {
    Text(value,color=tint,fontSize=size.sp,lineHeight=(size+4).sp,textAlign=TextAlign.Center)
}

@Composable private fun Pill(label:String,tint:Color,width:Int=154,action:()->Unit) {
    Box(Modifier.width(width.dp).heightIn(min=40.dp).background(tint.copy(alpha=.15f),CircleShape)
        .clickable(role=Role.Button,onClick=action).padding(horizontal=10.dp,vertical=6.dp),contentAlignment=Alignment.Center) {
        Label(label,tint,14)
    }
}
