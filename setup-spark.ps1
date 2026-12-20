# Run from the repository root. Dot-source to keep settings in this shell.
if (!(Test-Path .venv/Scripts/python.exe)) { throw "Run uv sync --extra spark first" }
$localJava = Get-ChildItem .venv/java -Directory -ErrorAction SilentlyContinue | Select-Object -First 1
if ($localJava) { $env:JAVA_HOME = $localJava.FullName }
if (!(Test-Path "$env:JAVA_HOME/bin/javac.exe")) { throw "Set JAVA_HOME to a full JDK 21" }
$env:DELTA_JAR_DIR = (Resolve-Path .venv).Path
$env:PYSPARK_PYTHON = (Resolve-Path .venv/Scripts/python.exe).Path

function Initialize-CricketJar($name, $location, $digest) {
    $target = Join-Path $env:DELTA_JAR_DIR $name
    if (!(Test-Path -LiteralPath $target)) {
        Invoke-WebRequest -UseBasicParsing "https://repo.maven.apache.org/maven2/$location" -OutFile $target -ErrorAction Stop
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $digest) {
        throw "Unexpected SHA256 for $name"
    }
}
Initialize-CricketJar 'delta-spark_2.13-4.0.0.jar' 'io/delta/delta-spark_2.13/4.0.0/delta-spark_2.13-4.0.0.jar' '538511702AAE0EF6973A6A70AF3D4543C9009F8EDBED786A00737E2D3CD7F04E'
Initialize-CricketJar 'delta-storage-4.0.0.jar' 'io/delta/delta-storage/4.0.0/delta-storage-4.0.0.jar' '9BDB9FB450F1E119EBA53FEB427F331B0D09072D26485B8273883AD72C9A2E1D'
Initialize-CricketJar 'localfs.jar' 'com/globalmentor/hadoop-bare-naked-local-fs/0.1.0/hadoop-bare-naked-local-fs-0.1.0.jar' 'E0CC30FB0531EB0B59468DC0ABF5B257533D2365B5E9F45E795EDD707AA78C62'
& "$env:JAVA_HOME/bin/javac.exe" -proc:none -classpath ".venv/localfs.jar;.venv/Lib/site-packages/pyspark/jars/*" -d .venv/classes LocalContext.java
if ($LASTEXITCODE -ne 0) { throw "Compilation failed" }
