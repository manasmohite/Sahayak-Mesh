package com.sp19.sahayakmesh

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Hub
import androidx.compose.material.icons.filled.Psychology
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import com.sp19.sahayakmesh.service.MeshForegroundService
import com.sp19.sahayakmesh.slice.VerticalSliceManager
import com.sp19.sahayakmesh.slice.VerticalSliceScreen
import com.sp19.sahayakmesh.spike.llm.LlmBenchmarkScreen
import com.sp19.sahayakmesh.spike.llm.MediaPipeLlmRunner
import com.sp19.sahayakmesh.spike.nearby.NearbySpikeManager
import com.sp19.sahayakmesh.spike.nearby.NearbySpikeScreen
import androidx.compose.material.icons.filled.SendAndArchive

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
    val tabTitles = listOf("Vertical Slice (Stage 4)", "Nearby Mesh (S2)", "Gemma LLM (S1)")

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Sahayak Mesh — Offline Base") },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.primaryContainer,
                    titleContentColor = MaterialTheme.colorScheme.onPrimaryContainer
                )
            )
        }
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            TabRow(selectedTabIndex = selectedTab) {
                Tab(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    text = { Text(tabTitles[0], fontSize = 11.sp) },
                    icon = { Icon(Icons.Default.SendAndArchive, contentDescription = null) }
                )
                Tab(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    text = { Text(tabTitles[1], fontSize = 11.sp) },
                    icon = { Icon(Icons.Default.Hub, contentDescription = null) }
                )
                Tab(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    text = { Text(tabTitles[2], fontSize = 11.sp) },
                    icon = { Icon(Icons.Default.Psychology, contentDescription = null) }
                )
            }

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
            primary = Color(0xFF00695C),
            primaryContainer = Color(0xFFE0F2F1),
            secondary = Color(0xFF004D40),
            secondaryContainer = Color(0xFFE8EAF6),
            tertiary = Color(0xFFE65100),
            tertiaryContainer = Color(0xFFFFF3E0)
        ),
        content = content
    )
}
