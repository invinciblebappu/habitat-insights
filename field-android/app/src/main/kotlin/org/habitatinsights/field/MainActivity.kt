package org.habitatinsights.field

import android.Manifest
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import org.habitatinsights.field.ui.FieldTheme
import org.habitatinsights.field.ui.FieldViewModel
import org.habitatinsights.field.ui.Root

class MainActivity : ComponentActivity() {
    private val vm: FieldViewModel by viewModels()

    private val locationPermission = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        if (granted[Manifest.permission.ACCESS_FINE_LOCATION] == true) vm.startGps()
        else vm.say("Location permission is needed to navigate to plots and record GPS positions.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        locationPermission.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
        setContent { FieldTheme { Root(vm) } }
    }
}
