package com.sp19.sahayakmesh

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Hub
import androidx.compose.material.icons.filled.Psychology
import androidx.compose.material.icons.filled.SendAndArchive
import androidx.compose.material.icons.filled.Shield
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.sp19.sahayakmesh.service.MeshForegroundService
import com.sp19.sahayakmesh.slice.VerticalSliceManager
import com.sp19.sahayakmesh.slice.VerticalSliceScreen
import com.sp19.sahayakmesh.spike.llm.LlmBenchmarkScreen
import com.sp19.sahayakmesh.spike.llm.MediaPipeLlmRunner
import com.sp19.sahayakmesh.spike.nearby.NearbySpikeManager
import com.sp19.sahayakmesh.spike.nearby.NearbySpikeScreen

class MainActivity : ComponentActivity() {

    private lateinit var nearbySpikeManager: NearbySpikeManager
    private lateinit var mediaPipeLlmRunner: MediaPipeLlmRunner
    private lateinit var verticalSliceManager: VerticalSliceManager

    private val requiredPermissions: Array<String>
        get() {
            val list = mutableListOf<String>()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                list.add(Manifest.permission.BLUETOOTH_SCAN)
                list.add(Manifest.permission.BLUETOOTH_ADVERTISE)
                list.add(Manifest.permission.BLUETOOTH_CONNECT)
            } else {
                list.add(Manifest.permission.BLUETOOTH)
                list.add(Manifest.permission.BLUETOOTH_ADMIN)
                list.add(Manifest.permission.ACCESS_FINE_LOCATION)
            }

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                list.add(Manifest.permission.NEARBY_WIFI_DEVICES)
                list.add(Manifest.permission.POST_NOTIFICATIONS)
            }
            return list.toTypedArray()
        }

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { permissions ->
        val allGranted = permissions.entries.all { it.value }
        if (allGranted) {
            nearbySpikeManager.appendLog("All Bluetooth and Location permissions granted!")
            MeshForegroundService.startService(this)
        } else {
            nearbySpikeManager.appendLog("Warning: Some permissions were denied. Nearby may fail.")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        nearbySpikeManager = NearbySpikeManager(this)
        mediaPipeLlmRunner = MediaPipeLlmRunner(this)
        verticalSliceManager = VerticalSliceManager(this)

        checkAndRequestPermissions()

        setContent {
            SahayakMeshTheme {
                MainSpikeApp(
                    sliceManager = verticalSliceManager,
                    nearbyManager = nearbySpikeManager,
                    llmRunner = mediaPipeLlmRunner
                )
            }
        }
    }

    private fun checkAndRequestPermissions() {
        val missing = requiredPermissions.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            permissionLauncher.launch(missing.toTypedArray())
        } else {
            MeshForegroundService.startService(this)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        verticalSliceManager.stopMesh()
        nearbySpikeManager.stopMesh()
        mediaPipeLlmRunner.close()
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MainSpikeApp(
    sliceManager: VerticalSliceManager,
    nearbyManager: NearbySpikeManager,
    llmRunner: MediaPipeLlmRunner
) {
    var selectedTab by remember { mutableStateOf(0) }
    val isMeshActive by sliceManager.isMeshActive.collectAsState()
    val peerCount by sliceManager.connectedPeers.collectAsState()

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = "Sahayak Mesh",
                            fontWeight = FontWeight.Bold,
                            fontSize = 18.sp
                        )
                        Text(
                            text = "Offline Disaster Relief Console",
                            fontSize = 11.sp,
                            color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.78f)
                        )
                    }
                },
                actions = {
                    Surface(
                        color = if (isMeshActive) Color(0xFF0F766E) else Color(0xFF546E7A),
                        shape = RoundedCornerShape(999.dp),
                        modifier = Modifier.padding(end = 12.dp)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(7.dp)
                                    .clip(CircleShape)
                                    .background(if (isMeshActive) Color(0xFF69F0AE) else Color(0xFFCFD8DC))
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = if (isMeshActive) "${peerCount.size} LIVE" else "IDLE",
                                color = Color.White,
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.primaryContainer,
                    titleContentColor = MaterialTheme.colorScheme.onPrimaryContainer
                )
            )
        },
        bottomBar = {
            NavigationBar(
                containerColor = MaterialTheme.colorScheme.surface,
                tonalElevation = 4.dp
            ) {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Default.SendAndArchive, contentDescription = "Mesh Hub") },
                    label = { Text("Mesh Hub", fontSize = 11.sp, fontWeight = FontWeight.SemiBold) }
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    icon = { Icon(Icons.Default.Hub, contentDescription = "Radio Lab") },
                    label = { Text("Radio Lab", fontSize = 11.sp, fontWeight = FontWeight.SemiBold) }
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Default.Psychology, contentDescription = "Edge AI") },
                    label = { Text("Edge AI", fontSize = 11.sp, fontWeight = FontWeight.SemiBold) }
                )
            }
        }
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            when (selectedTab) {
                0 -> VerticalSliceScreen(manager = sliceManager)
                1 -> NearbySpikeScreen(manager = nearbyManager)
                2 -> LlmBenchmarkScreen(runner = llmRunner)
            }
        }
    }
}

@Composable
fun SahayakMeshTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = lightColorScheme(
            primary = Color(0xFF005B4F),
            onPrimary = Color.White,
            primaryContainer = Color(0xFFD7EFEA),
            onPrimaryContainer = Color(0xFF003730),
            secondary = Color(0xFF3949AB),
            onSecondary = Color.White,
            secondaryContainer = Color(0xFFE8EAF6),
            onSecondaryContainer = Color(0xFF1A237E),
            tertiary = Color(0xFFBF360C),
            onTertiary = Color.White,
            tertiaryContainer = Color(0xFFFFEDE5),
            onTertiaryContainer = Color(0xFF4E1600),
            background = Color(0xFFF3F6F5),
            onBackground = Color(0xFF16201E),
            surface = Color(0xFFFFFFFF),
            onSurface = Color(0xFF16201E),
            surfaceVariant = Color(0xFFEAF0EE),
            onSurfaceVariant = Color(0xFF435350),
            outline = Color(0xFFCFDAD7),
            error = Color(0xFFC62828),
            errorContainer = Color(0xFFFFEBEE),
            onErrorContainer = Color(0xFF7F0000)
        ),
        content = content
    )
}
