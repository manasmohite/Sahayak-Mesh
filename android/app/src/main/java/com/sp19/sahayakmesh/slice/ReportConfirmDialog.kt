package com.sp19.sahayakmesh.slice

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sp19.sahayakmesh.spike.llm.ExtractedFields
import com.sp19.sahayakmesh.spike.llm.ResourceType
import com.sp19.sahayakmesh.spike.llm.ValidationResult

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ReportConfirmDialog(
    validationResult: ValidationResult,
    onDismiss: () -> Unit,
    onConfirmed: (ExtractedFields) -> Unit
) {
    val initial = validationResult.extracted ?: ExtractedFields(
        res = ResourceType.FOOD_PACK,
        qty = 1,
        urg = 3,
        ppl = 50,
        note = ""
    )

    var selectedRes by remember { mutableStateOf(initial.res) }
    var qtyText by remember { mutableStateOf(initial.qty.toString()) }
    var urgValue by remember { mutableStateOf(initial.urg.toFloat()) }
    var pplText by remember { mutableStateOf(initial.ppl?.toString() ?: "") }
    var noteText by remember { mutableStateOf(initial.note ?: "") }
    var resDropdownExpanded by remember { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Column {
                Text("Confirm Report Before Mesh Broadcast", fontSize = 16.sp, fontWeight = FontWeight.Bold)
                Text(
                    text = "Extraction source: ${validationResult.method.name}",
                    fontSize = 11.sp,
                    color = Color.Gray
                )
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text("Resource Type:", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                ExposedDropdownMenuBox(
                    expanded = resDropdownExpanded,
                    onExpandedChange = { resDropdownExpanded = it }
                ) {
                    OutlinedTextField(
                        value = selectedRes.code,
                        onValueChange = {},
                        readOnly = true,
                        trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded = resDropdownExpanded) },
                        modifier = Modifier
                            .fillMaxWidth()
                            .menuAnchor()
                    )
                    ExposedDropdownMenu(
                        expanded = resDropdownExpanded,
                        onDismissRequest = { resDropdownExpanded = false }
                    ) {
                        ResourceType.values().forEach { resEnum ->
                            DropdownMenuItem(
                                text = { Text(resEnum.code) },
                                onClick = {
                                    selectedRes = resEnum
                                    resDropdownExpanded = false
                                }
                            )
                        }
                    }
                }

                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = qtyText,
                        onValueChange = { qtyText = it.filter { ch -> ch.isDigit() } },
                        label = { Text("Quantity", fontSize = 11.sp) },
                        modifier = Modifier.weight(1f),
                        singleLine = true
                    )
                    OutlinedTextField(
                        value = pplText,
                        onValueChange = { pplText = it.filter { ch -> ch.isDigit() } },
                        label = { Text("People Affected", fontSize = 11.sp) },
                        modifier = Modifier.weight(1f),
                        singleLine = true
                    )
                }

                Text("Urgency Level: ${urgValue.toInt()} / 5", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                Slider(
                    value = urgValue,
                    onValueChange = { urgValue = it },
                    valueRange = 1f..5f,
                    steps = 3
                )

                OutlinedTextField(
                    value = noteText,
                    onValueChange = { if (it.length <= 40) noteText = it },
                    label = { Text("Observation Note (max 40 chars)", fontSize = 11.sp) },
                    modifier = Modifier.fillMaxWidth(),
                    supportingText = { Text("${noteText.length} / 40") }
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val finalQty = qtyText.toIntOrNull()?.coerceIn(1, 999) ?: 1
                    val finalPpl = pplText.toIntOrNull()?.coerceIn(0, 9999)
                    val finalFields = ExtractedFields(
                        res = selectedRes,
                        qty = finalQty,
                        urg = urgValue.toInt().coerceIn(1, 5),
                        ppl = finalPpl,
                        note = noteText.take(40)
                    )
                    onConfirmed(finalFields)
                },
                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.primary)
            ) {
                Text("Confirm & Queue into Mesh")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}
