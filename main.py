# -*- coding: utf-8 -*-
"""
タッチ対応描画アプリケーション
定規モードとコンパスモードで幾何図形を作図
教師モード・生徒モード対応
"""

import pygame
import math
import time
import json
import os
from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict, Any, Callable
from enum import Enum, auto
from abc import ABC, abstractmethod
import threading

# スクリーンリーダー連携TTS用
try:
    import accessible_output2.outputs.auto
    TTS_AVAILABLE = True
except ImportError:
    TTS_AVAILABLE = False
    print("accessible_output2がインストールされていません。pip install accessible_output2 を実行してください。")


# ============================================================================
# ユーザーモード（教師/生徒）
# ============================================================================

class UserMode(Enum):
    """ユーザーモード"""
    STUDENT = auto()   # 生徒モード
    TEACHER = auto()   # 教師モード


# ============================================================================
# 設定クラス
# ============================================================================

@dataclass
class Settings:
    """アプリケーション全体の設定を管理するクラス"""
    
    # 画面設定
    screen_width: int = 1280
    screen_height: int = 800
    background_color: Tuple[int, int, int] = (0, 0, 0)

    # 長押し設定
    long_press_duration: float = 2.0  # 長押し成立時間（秒）
    long_press_beep_interval: float = 0.5  # ビープ音間隔（秒）
    long_press_move_threshold: int = 15  # 長押し中の移動許容距離（px）
    
    # 短押し（スナップ）設定
    short_press_duration: float = 0.3  # 短押し判定時間（秒）
    short_press_move_threshold: int = 20  # 短押し中の移動許容距離（px）
    
    # スナップ設定（点の当たり判定にも使用）
    snap_search_radius: int = 50  # スナップ探索半径・点の当たり判定（px）
    
    # 作図設定
    line_color: Tuple[int, int, int] = (255, 255, 255)
    line_width: int = 10
    arc_color: Tuple[int, int, int] = (255, 255, 255)
    correction_threshold: int = 150  # 補正許容距離（px）
    endpoint_snap_distance: int = 80  # 端点スナップ距離（px）
    
    # コンパス設定
    clock_update_interval: float = 0.5  # クロックポジション更新間隔（秒）
    distance_unit_px: int = 100  # 1cm = 100px
    compass_recovery_threshold: int = 150  # 復帰モードへの閾値（px）
    compass_normal_threshold: int = 50  # 通常モードへ戻る閾値（px）
    
    # 頂点描画設定
    vertex_radius: int = 10
    endpoint_color: Tuple[int, int, int] = (0, 255, 100) # 端点
    intersection_color: Tuple[int, int, int] = (0, 255, 100)  # 交点
    center_color: Tuple[int, int, int] = (0, 255, 100)  # 中心点
    
    # 効果音周波数
    beep_frequency: int = 800
    snap_frequency: int = 1200
    success_frequency: int = 1000
    failure_frequency: int = 400
    
    # TTS設定
    tts_interrupt_by_default: bool = True  # デフォルトで新しい読み上げを優先するか
    
    # 効果音ループ間隔（秒） - 短いほど頻繁に再生
    sound_loop_interval: float = 0.15
    
    # 実線の色（教師モードで描画）
    solid_line_color: Tuple[int, int, int] = (255, 0, 0)  # 赤
    solid_arc_color: Tuple[int, int, int] = (255, 0, 0)  # 赤
    # 補助線の色（生徒モードで描画）
    auxiliary_line_color: Tuple[int, int, int] = (255, 255, 0)
    auxiliary_arc_color: Tuple[int, int, int] = (255, 255, 0)
    
    # 保存ファイルパス
    solid_save_file: str = "solid_shapes.json"
    auxiliary_save_file: str = "auxiliary_shapes.json"
    
    # 命名用長押し時間
    naming_long_press_duration: float = 2.0
    
    # 線への接触判定距離
    line_touch_distance: int = 20
    
    # 分度器モード設定
    protractor_angle_step: int = 5  # 角度の刻み（度）
    measurement_point_color: Tuple[int, int, int] = (0, 255, 100)


# グローバル設定インスタンス
settings = Settings()

# 保存ディレクトリ（実行時に設定）
SAVE_DIR = os.path.dirname(os.path.abspath(__file__))

# 中心点を作図するかどうか（Pキーでトグル）
DRAW_CENTER_POINT = True


# ============================================================================
# 効果音とTTS
# ============================================================================

class SoundManager:
    """効果音とTTS管理クラス"""
    
    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
        
        # 効果音を事前生成してキャッシュ
        self._sounds: Dict[str, pygame.mixer.Sound] = {}
        self._init_sounds()
        
        # ループ再生用（タイマーベース）- 複数同時再生対応
        self._loop_threads: Dict[str, threading.Thread] = {}
        self._active_loops: set = set()  # 現在ループ中の効果音名のセット
        self._loop_lock = threading.Lock()
        
        # TTS関連（accessible_output2）
        self.tts_output = None
        self.tts_interrupt_default = settings.tts_interrupt_by_default
        
        if TTS_AVAILABLE:
            try:
                self.tts_output = accessible_output2.outputs.auto.Auto()
            except Exception as e:
                print(f"TTS初期化エラー: {e}")
                self.tts_output = None
    
    def _init_sounds(self):
        """効果音を事前生成"""
        self._sounds['beep'] = self._generate_tone(settings.beep_frequency, 0.1)
        self._sounds['snap'] = self._generate_tone(settings.snap_frequency, 0.05)
        self._sounds['success'] = self._generate_tone(settings.success_frequency, 0.2)
        self._sounds['failure'] = self._generate_tone(settings.failure_frequency, 0.3)
        # 円完成音
        self._sounds['complete1'] = self._generate_tone(800, 0.1)
        self._sounds['complete2'] = self._generate_tone(1000, 0.1)
        self._sounds['complete3'] = self._generate_tone(1200, 0.1)
        # 通常モード復帰音（高い音）
        self._sounds['recovery_return'] = self._generate_tone(1000, 0.1)
        
        # 外部WAVファイルを読み込み
        sound_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sound")
        
        # 線用効果音（ループ）
        self._load_sound('line_auxiliary', os.path.join(sound_folder, 'line_auxiliary.wav'))
        self._load_sound('line_solid', os.path.join(sound_folder, 'line_solid.wav'))
        self._load_sound('arc_auxiliary', os.path.join(sound_folder, 'arc_auxiliary.wav'))
        self._load_sound('arc_solid', os.path.join(sound_folder, 'arc_solid.wav'))
        
        # 点用効果音（単発）
        self._load_sound('point_endpoint', os.path.join(sound_folder, 'point_endpoint.wav'))
        self._load_sound('point_intersection', os.path.join(sound_folder, 'point_intersection.wav'))
        self._load_sound('point_center', os.path.join(sound_folder, 'point_center.wav'))
        
        # コンパス復帰モード用警告音
        self._load_sound('compass_warning', os.path.join(sound_folder, 'compass_warning.wav'))
    
    def _load_sound(self, name: str, path: str):
        """外部音声ファイルを読み込み"""
        try:
            if os.path.exists(path):
                self._sounds[name] = pygame.mixer.Sound(path)
            else:
                print(f"Warning: Sound file not found: {path}")
        except Exception as e:
            print(f"Error loading sound {path}: {e}")
    
    def _generate_tone(self, frequency: int, duration: float = 0.1) -> pygame.mixer.Sound:
        """指定周波数のトーン音を生成"""
        sample_rate = 44100
        n_samples = int(sample_rate * duration)
        
        import array
        buf = array.array('h', [0] * n_samples)
        
        for i in range(n_samples):
            t = i / sample_rate
            # エンベロープ（フェードイン/アウト）
            envelope = 1.0
            fade_samples = int(sample_rate * 0.01)
            if i < fade_samples:
                envelope = i / fade_samples
            elif i > n_samples - fade_samples:
                envelope = (n_samples - i) / fade_samples
            
            value = int(32767 * 0.5 * envelope * math.sin(2 * math.pi * frequency * t))
            buf[i] = value
        
        sound = pygame.mixer.Sound(buffer=buf)
        return sound
    
    def play_beep(self):
        """ビープ音を再生"""
        self._sounds['beep'].play()
    
    def play_snap(self):
        """スナップ音を再生"""
        self._sounds['snap'].play()
    
    def play_success(self):
        """成功音を再生"""
        self._sounds['success'].play()
    
    def play_failure(self):
        """失敗音を再生"""
        self._sounds['failure'].play()
    
    def play_recovery_warning(self):
        """復帰モード警告音を再生"""
        if 'compass_warning' in self._sounds:
            self._sounds['compass_warning'].play()
        else:
            # WAVファイルがない場合はフォールバック
            self._sounds['failure'].play()
    
    def play_recovery_return(self):
        """通常モード復帰音を再生"""
        self._sounds['recovery_return'].play()
    
    def play_complete_circle(self):
        """円完成音を再生（上昇音）"""
        def _play():
            self._sounds['complete1'].play()
            time.sleep(0.12)
            self._sounds['complete2'].play()
            time.sleep(0.12)
            self._sounds['complete3'].play()
        
        thread = threading.Thread(target=_play, daemon=True)
        thread.start()
    
    def speak(self, text: str, interrupt: Optional[bool] = None):
        """TTSで読み上げ（accessible_output2）
        
        Args:
            text: 読み上げるテキスト
            interrupt: True=現在の音声を停止して新たに再生、False=キューに追加
                       None=デフォルト設定（settings.tts_interrupt_by_default）を使用
        """
        if interrupt is None:
            interrupt = self.tts_interrupt_default
        
        if self.tts_output:
            try:
                self.tts_output.speak(text, interrupt=interrupt)
            except Exception as e:
                print(f"[TTS Error] {e}")
                print(f"[TTS] {text}")
        else:
            print(f"[TTS] {text}")
    
    def speak_immediate(self, text: str):
        """TTSで即時読み上げ（現在の読み上げを中断して優先読み上げ）"""
        self.speak(text, interrupt=True)
    
    def speak_clock(self, text: str):
        """クロックポジション用TTS（interruptはデフォルト設定に従う）"""
        self.speak(text, interrupt=self.tts_interrupt_default)
    
    def cancel_pending_tts(self):
        """保留中のTTSをキャンセル（accessible_output2では空実装）"""
        # accessible_output2はキュー管理しないため、何もしない
        pass
    
    def cancel_all_tts(self):
        """全てのTTSをキャンセル（無音を発話して停止）"""
        if self.tts_output:
            try:
                self.tts_output.speak("", interrupt=True)
            except:
                pass
    
    def _loop_worker(self, sound_name: str):
        """ループ再生ワーカースレッド"""
        while True:
            with self._loop_lock:
                if sound_name not in self._active_loops:
                    break
            
            if sound_name in self._sounds:
                self._sounds[sound_name].play()
            
            # 設定された間隔で再生
            time.sleep(settings.sound_loop_interval)
    
    def play_loop(self, sound_name: str):
        """ループ再生を開始（タイマーベース）- 他のループを停止せず追加"""
        if sound_name not in self._sounds:
            return
        
        with self._loop_lock:
            if sound_name in self._active_loops:
                return  # 既にこの音声をループ中
            
            self._active_loops.add(sound_name)
        
        # 最初の再生は即座に行う
        self._sounds[sound_name].play()
        
        # ループスレッドを開始
        thread = threading.Thread(target=self._loop_worker, args=(sound_name,), daemon=True)
        self._loop_threads[sound_name] = thread
        thread.start()
    
    def stop_loop_sound(self, sound_name: str):
        """特定のループ再生を停止"""
        with self._loop_lock:
            if sound_name in self._active_loops:
                self._active_loops.discard(sound_name)
        
        # スレッドが終了するのを待つ
        if sound_name in self._loop_threads:
            thread = self._loop_threads.pop(sound_name, None)
            if thread and thread.is_alive():
                thread.join(timeout=settings.sound_loop_interval + 0.1)
    
    def stop_loop(self):
        """全てのループ再生を停止"""
        with self._loop_lock:
            sounds_to_stop = list(self._active_loops)
            self._active_loops.clear()
        
        # 全てのスレッドが終了するのを待つ
        for sound_name in sounds_to_stop:
            if sound_name in self._loop_threads:
                thread = self._loop_threads.pop(sound_name, None)
                if thread and thread.is_alive():
                    thread.join(timeout=settings.sound_loop_interval + 0.1)
    
    def update_active_loops(self, desired_sounds: set):
        """必要なループ音のセットに基づいてループを更新
        
        Args:
            desired_sounds: 再生したい効果音名のセット
        """
        with self._loop_lock:
            current = set(self._active_loops)
        
        # 停止すべき音
        to_stop = current - desired_sounds
        # 開始すべき音
        to_start = desired_sounds - current
        
        for sound_name in to_stop:
            self.stop_loop_sound(sound_name)
        
        for sound_name in to_start:
            self.play_loop(sound_name)
    
    def play_point_sound(self, vertex_type: 'VertexType'):
        """点の種類に応じた効果音を単発再生"""
        sound_map = {
            VertexType.ENDPOINT: 'point_endpoint',
            VertexType.INTERSECTION: 'point_intersection',
            VertexType.CENTER: 'point_center',
            VertexType.MEASUREMENT: 'point_endpoint'  # 測定点は端点と同じ効果音
        }
        sound_name = sound_map.get(vertex_type)
        if sound_name and sound_name in self._sounds:
            self._sounds[sound_name].play()
    
    def play_shape_sound(self, shape_type: 'ShapeType', is_solid: bool):
        """図形の種類に応じた効果音をループ再生"""
        if shape_type == ShapeType.LINE:
            sound_name = 'line_solid' if is_solid else 'line_auxiliary'
        else:  # ARC
            sound_name = 'arc_solid' if is_solid else 'arc_auxiliary'
        
        self.play_loop(sound_name)
    
    def shutdown(self):
        """終了処理"""
        self.stop_loop()
        self.cancel_all_tts()


# ============================================================================
# ジオメトリクラス
# ============================================================================

class VertexType(Enum):
    """頂点の種類"""
    ENDPOINT = auto()      # 端点
    INTERSECTION = auto()  # 交点
    CENTER = auto()        # 中心点
    MEASUREMENT = auto()   # 測定点（分度器モード）


@dataclass
class Vertex:
    """頂点クラス"""
    x: float
    y: float
    vertex_type: VertexType
    name: Optional[str] = None  # 命名機能用
    is_solid: bool = True  # 実線の頂点かどうか
    
    @property
    def pos(self) -> Tuple[float, float]:
        return (self.x, self.y)
    
    def distance_to(self, x: float, y: float) -> float:
        return math.sqrt((self.x - x) ** 2 + (self.y - y) ** 2)


class ShapeType(Enum):
    """図形の種類"""
    LINE = auto()  # 直線
    ARC = auto()   # 円弧


@dataclass
class Line:
    """直線クラス"""
    start: Tuple[float, float]
    end: Tuple[float, float]
    shape_type: ShapeType = ShapeType.LINE
    name: Optional[str] = None  # 命名機能用
    is_solid: bool = True  # 実線かどうか
    
    def get_direction(self) -> Tuple[float, float]:
        """方向ベクトルを取得（正規化）"""
        dx = self.end[0] - self.start[0]
        dy = self.end[1] - self.start[1]
        length = math.sqrt(dx * dx + dy * dy)
        if length < 0.001:
            return (1, 0)
        return (dx / length, dy / length)
    
    def length(self) -> float:
        """線の長さを取得"""
        dx = self.end[0] - self.start[0]
        dy = self.end[1] - self.start[1]
        return math.sqrt(dx * dx + dy * dy)


@dataclass
class Arc:
    """円弧クラス"""
    center: Tuple[float, float]
    radius: float
    start_angle: float  # ラジアン
    end_angle: float    # ラジアン
    is_full_circle: bool = False
    clockwise: bool = True  # 描画方向
    shape_type: ShapeType = ShapeType.ARC
    name: Optional[str] = None  # 命名機能用
    is_solid: bool = True  # 実線かどうか
    
    def get_point_at_angle(self, angle: float) -> Tuple[float, float]:
        """指定角度の円周上の点を取得"""
        x = self.center[0] + self.radius * math.cos(angle)
        y = self.center[1] + self.radius * math.sin(angle)
        return (x, y)


class GeometryManager:
    """図形と頂点を管理するクラス"""
    
    def __init__(self):
        self.vertices: List[Vertex] = []
        self.lines: List[Line] = []
        self.arcs: List[Arc] = []
    
    def add_vertex(self, x: float, y: float, vertex_type: VertexType, is_solid: bool = True) -> Vertex:
        """頂点を追加（重複チェック付き）"""
        # 近くに既存頂点があれば追加しない
        for v in self.vertices:
            if v.distance_to(x, y) < 5:
                return v
        
        vertex = Vertex(x, y, vertex_type, is_solid=is_solid)
        self.vertices.append(vertex)
        return vertex
    
    def add_line(self, line: Line):
        """直線を追加し、交点を計算"""
        is_solid = line.is_solid
        
        # 端点を登録
        start_v = self.add_vertex(line.start[0], line.start[1], VertexType.ENDPOINT, is_solid=is_solid)
        end_v = self.add_vertex(line.end[0], line.end[1], VertexType.ENDPOINT, is_solid=is_solid)
        
        # 既存線との交点を計算
        for existing_line in self.lines:
            intersection = self._line_line_intersection(line, existing_line)
            if intersection:
                self.add_vertex(intersection[0], intersection[1], VertexType.INTERSECTION, is_solid=is_solid)
        
        # 既存円弧との交点を計算
        for arc in self.arcs:
            intersections = self._line_arc_intersection(line, arc)
            for point in intersections:
                self.add_vertex(point[0], point[1], VertexType.INTERSECTION, is_solid=is_solid)
        
        self.lines.append(line)
        
        # 名前付き端点同士が接続された場合、自動命名
        self._auto_name_line(line, start_v, end_v)
    
    def _auto_name_line(self, line: Line, start_v: Vertex, end_v: Vertex):
        """端点の名前から線を自動命名"""
        if start_v.name and end_v.name:
            line.name = f"線{start_v.name}{end_v.name}"
    
    def add_arc(self, arc: Arc, draw_center: bool = True):
        """円弧を追加し、交点を計算"""
        is_solid = arc.is_solid
        
        # 中心点を登録（設定がONの場合のみ）
        if draw_center:
            self.add_vertex(arc.center[0], arc.center[1], VertexType.CENTER, is_solid=is_solid)
        
        # 端点を登録（完全な円でない場合）
        if not arc.is_full_circle:
            start_point = arc.get_point_at_angle(arc.start_angle)
            end_point = arc.get_point_at_angle(arc.end_angle)
            self.add_vertex(start_point[0], start_point[1], VertexType.ENDPOINT, is_solid=is_solid)
            self.add_vertex(end_point[0], end_point[1], VertexType.ENDPOINT, is_solid=is_solid)
        
        # 既存線との交点を計算
        for line in self.lines:
            intersections = self._line_arc_intersection(line, arc)
            for point in intersections:
                self.add_vertex(point[0], point[1], VertexType.INTERSECTION, is_solid=is_solid)
        
        # 既存円弧との交点を計算
        for existing_arc in self.arcs:
            intersections = self._arc_arc_intersection(arc, existing_arc)
            for point in intersections:
                self.add_vertex(point[0], point[1], VertexType.INTERSECTION, is_solid=is_solid)
        
        self.arcs.append(arc)
    
    def find_nearest_vertex(self, x: float, y: float, max_distance: float) -> Optional[Vertex]:
        """指定位置から最も近い頂点を探索"""
        nearest = None
        min_dist = max_distance
        
        for vertex in self.vertices:
            dist = vertex.distance_to(x, y)
            if dist < min_dist:
                min_dist = dist
                nearest = vertex
        
        return nearest
    
    def _line_line_intersection(self, line1: Line, line2: Line) -> Optional[Tuple[float, float]]:
        """2直線の交点を計算"""
        x1, y1 = line1.start
        x2, y2 = line1.end
        x3, y3 = line2.start
        x4, y4 = line2.end
        
        denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(denom) < 0.001:
            return None
        
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
        u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denom
        
        if 0 <= t <= 1 and 0 <= u <= 1:
            x = x1 + t * (x2 - x1)
            y = y1 + t * (y2 - y1)
            return (x, y)
        
        return None
    
    def _line_arc_intersection(self, line: Line, arc: Arc) -> List[Tuple[float, float]]:
        """直線と円弧の交点を計算"""
        intersections = []
        
        cx, cy = arc.center
        r = arc.radius
        x1, y1 = line.start
        x2, y2 = line.end
        
        dx = x2 - x1
        dy = y2 - y1
        
        fx = x1 - cx
        fy = y1 - cy
        
        a = dx * dx + dy * dy
        b = 2 * (fx * dx + fy * dy)
        c = fx * fx + fy * fy - r * r
        
        discriminant = b * b - 4 * a * c
        
        if discriminant < 0 or a < 0.001:
            return intersections
        
        discriminant = math.sqrt(discriminant)
        
        for sign in [-1, 1]:
            t = (-b + sign * discriminant) / (2 * a)
            if 0 <= t <= 1:
                px = x1 + t * dx
                py = y1 + t * dy
                
                # 円弧の角度範囲内かチェック
                angle = math.atan2(py - cy, px - cx)
                if arc.is_full_circle or self._angle_in_arc_range(angle, arc):
                    intersections.append((px, py))
        
        return intersections
    
    def _arc_arc_intersection(self, arc1: Arc, arc2: Arc) -> List[Tuple[float, float]]:
        """2つの円弧の交点を計算"""
        intersections = []
        
        cx1, cy1 = arc1.center
        cx2, cy2 = arc2.center
        r1 = arc1.radius
        r2 = arc2.radius
        
        d = math.sqrt((cx2 - cx1) ** 2 + (cy2 - cy1) ** 2)
        
        if d > r1 + r2 or d < abs(r1 - r2) or d < 0.001:
            return intersections
        
        a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
        h_sq = r1 * r1 - a * a
        
        if h_sq < 0:
            return intersections
        
        h = math.sqrt(h_sq)
        
        px = cx1 + a * (cx2 - cx1) / d
        py = cy1 + a * (cy2 - cy1) / d
        
        points = [
            (px + h * (cy2 - cy1) / d, py - h * (cx2 - cx1) / d),
            (px - h * (cy2 - cy1) / d, py + h * (cx2 - cx1) / d)
        ]
        
        for point in points:
            angle1 = math.atan2(point[1] - cy1, point[0] - cx1)
            angle2 = math.atan2(point[1] - cy2, point[0] - cx2)
            
            if ((arc1.is_full_circle or self._angle_in_arc_range(angle1, arc1)) and
                (arc2.is_full_circle or self._angle_in_arc_range(angle2, arc2))):
                intersections.append(point)
        
        return intersections
    
    def _angle_in_arc_range(self, angle: float, arc: Arc) -> bool:
        """角度が円弧の範囲内かチェック（描画方向を考慮）"""
        # 角度を0-2πに正規化
        def normalize(a):
            while a < 0:
                a += 2 * math.pi
            while a >= 2 * math.pi:
                a -= 2 * math.pi
            return a
        
        angle = normalize(angle)
        start = normalize(arc.start_angle)
        end = normalize(arc.end_angle)
        
        if arc.clockwise:
            # 時計回り（角度増加方向）: start から end へ正方向に進む
            # 角度の差分を計算
            arc_span = end - start
            while arc_span < 0:
                arc_span += 2 * math.pi
            
            # angleがstartからの正方向の距離
            angle_from_start = angle - start
            while angle_from_start < 0:
                angle_from_start += 2 * math.pi
            
            return angle_from_start <= arc_span
        else:
            # 反時計回り（角度減少方向）: start から end へ負方向に進む
            # 角度の差分を計算
            arc_span = start - end
            while arc_span < 0:
                arc_span += 2 * math.pi
            
            # angleがstartからの負方向の距離
            angle_from_start = start - angle
            while angle_from_start < 0:
                angle_from_start += 2 * math.pi
            
            return angle_from_start <= arc_span
    
    def clear(self):
        """全ての図形と頂点をクリア"""
        self.vertices.clear()
        self.lines.clear()
        self.arcs.clear()
    
    def clear_auxiliary(self):
        """補助線・補助点のみをクリア（実線は保持）"""
        self.vertices = [v for v in self.vertices if v.is_solid]
        self.lines = [l for l in self.lines if l.is_solid]
        self.arcs = [a for a in self.arcs if a.is_solid]
    
    def find_vertex_at(self, x: float, y: float, tolerance: float = 5) -> Optional[Vertex]:
        """指定位置の頂点を取得"""
        for v in self.vertices:
            if v.distance_to(x, y) < tolerance:
                return v
        return None
    
    def find_line_at(self, x: float, y: float, max_distance: float = None) -> Optional[Line]:
        """指定位置に最も近い線を探索"""
        if max_distance is None:
            max_distance = settings.line_touch_distance
        nearest = None
        min_dist = max_distance
        
        for line in self.lines:
            dist = self._point_to_line_distance(x, y, line)
            if dist < min_dist:
                min_dist = dist
                nearest = line
        
        return nearest
    
    def find_arc_at(self, x: float, y: float, max_distance: float = None) -> Optional[Arc]:
        """指定位置に最も近い弧を探索"""
        if max_distance is None:
            max_distance = settings.line_touch_distance
        nearest = None
        min_dist = max_distance
        
        for arc in self.arcs:
            dist = self._point_to_arc_distance(x, y, arc)
            if dist < min_dist:
                min_dist = dist
                nearest = arc
        
        return nearest
    
    def find_all_lines_at(self, x: float, y: float, max_distance: float = None) -> List[Line]:
        """指定位置にある全ての線を探索"""
        if max_distance is None:
            max_distance = settings.line_touch_distance
        result = []
        
        for line in self.lines:
            dist = self._point_to_line_distance(x, y, line)
            if dist < max_distance:
                result.append(line)
        
        return result
    
    def find_all_arcs_at(self, x: float, y: float, max_distance: float = None) -> List[Arc]:
        """指定位置にある全ての弧を探索"""
        if max_distance is None:
            max_distance = settings.line_touch_distance
        result = []
        
        for arc in self.arcs:
            dist = self._point_to_arc_distance(x, y, arc)
            if dist < max_distance:
                result.append(arc)
        
        return result
    
    def _point_to_line_distance(self, x: float, y: float, line: Line) -> float:
        """点と線分の距離を計算"""
        x1, y1 = line.start
        x2, y2 = line.end
        
        dx = x2 - x1
        dy = y2 - y1
        length_sq = dx * dx + dy * dy
        
        if length_sq < 0.001:
            return math.sqrt((x - x1)**2 + (y - y1)**2)
        
        t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / length_sq))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        
        return math.sqrt((x - proj_x)**2 + (y - proj_y)**2)
    
    def _point_to_arc_distance(self, x: float, y: float, arc: Arc) -> float:
        """点と弧の距離を計算"""
        cx, cy = arc.center
        dist_to_center = math.sqrt((x - cx)**2 + (y - cy)**2)
        return abs(dist_to_center - arc.radius)
    
    def delete_line(self, line: Line):
        """線を削除（削除した線に関連する端点・交点のみをチェックして削除）"""
        if line not in self.lines:
            return
        
        # 削除前に関連する位置を記録
        related_positions = [line.start, line.end]
        
        # 線を削除
        self.lines.remove(line)
        
        # 削除した線に関連する頂点のみをチェック
        self._cleanup_vertices_at_positions(related_positions)
    
    def delete_arc(self, arc: Arc):
        """弧を削除（削除した弧に関連する端点・中心・交点のみをチェックして削除）"""
        if arc not in self.arcs:
            return
        
        # 削除前に関連する位置を記録
        related_positions = [arc.center]
        if not arc.is_full_circle:
            related_positions.append(arc.get_point_at_angle(arc.start_angle))
            related_positions.append(arc.get_point_at_angle(arc.end_angle))
        
        # 弧を削除
        self.arcs.remove(arc)
        
        # 削除した弧に関連する頂点のみをチェック
        self._cleanup_vertices_at_positions(related_positions)
    
    def delete_vertex(self, vertex: Vertex) -> bool:
        """頂点を単体で削除
        
        Args:
            vertex: 削除する頂点
            
        Returns:
            bool: 削除に成功した場合True
        """
        if vertex not in self.vertices:
            return False
        
        # 中心点は関連する弧がなければ削除可能
        if vertex.vertex_type == VertexType.CENTER:
            has_arc = any(
                math.sqrt((arc.center[0] - vertex.x)**2 + (arc.center[1] - vertex.y)**2) < 5
                for arc in self.arcs
            )
            if has_arc:
                return False  # 関連する弧があるので削除不可
            self.vertices.remove(vertex)
            return True
        
        # 端点・交点は接続する図形がなければ削除可能
        connected = self._count_connected_shapes(vertex)
        if connected > 0:
            return False  # 接続する図形があるので削除不可
        
        self.vertices.remove(vertex)
        return True
    
    def _cleanup_vertices_at_positions(self, positions: List[Tuple[float, float]]):
        """指定された位置にある頂点のみをチェックし、不要なら削除
        
        削除した図形に関連する位置のみを処理し、無関係な頂点には影響しない。
        
        Args:
            positions: チェックする位置のリスト
        """
        vertices_to_remove = []
        
        for vertex in self.vertices:
            # この頂点が指定された位置のいずれかに近いかチェック
            is_at_position = any(
                math.sqrt((pos[0] - vertex.x)**2 + (pos[1] - vertex.y)**2) < 5
                for pos in positions
            )
            
            if not is_at_position:
                continue  # この頂点は関係ないのでスキップ
            
            # 頂点タイプに応じて削除判定
            should_remove = False
            
            if vertex.vertex_type == VertexType.CENTER:
                # 中心点：関連する弧がなければ削除
                has_arc = any(
                    math.sqrt((arc.center[0] - vertex.x)**2 + (arc.center[1] - vertex.y)**2) < 5
                    for arc in self.arcs
                )
                should_remove = not has_arc
            elif vertex.vertex_type == VertexType.INTERSECTION:
                # 交点：接続図形が1本以下になったら削除
                connected = self._count_connected_shapes(vertex)
                should_remove = connected <= 1
            elif vertex.vertex_type == VertexType.ENDPOINT:
                # 端点：接続する図形がなければ削除
                connected = self._count_connected_shapes(vertex)
                should_remove = connected == 0
            # MEASUREMENT点は削除しない（分度器モード用）
            
            if should_remove:
                vertices_to_remove.append(vertex)
        
        for v in vertices_to_remove:
            self.vertices.remove(v)
    
    def _count_connected_shapes(self, vertex: Vertex) -> int:
        """頂点に接続する図形数をカウント"""
        count = 0
        
        for line in self.lines:
            if (abs(line.start[0] - vertex.x) < 5 and abs(line.start[1] - vertex.y) < 5) or \
               (abs(line.end[0] - vertex.x) < 5 and abs(line.end[1] - vertex.y) < 5):
                count += 1
        
        for arc in self.arcs:
            if not arc.is_full_circle:
                start_point = arc.get_point_at_angle(arc.start_angle)
                end_point = arc.get_point_at_angle(arc.end_angle)
                if (abs(start_point[0] - vertex.x) < 5 and abs(start_point[1] - vertex.y) < 5) or \
                   (abs(end_point[0] - vertex.x) < 5 and abs(end_point[1] - vertex.y) < 5):
                    count += 1
        
        return count
    
    # ============================================================================
    # 保存・読み込み機能
    # ============================================================================
    
    def save_to_files(self, save_dir: str):
        """図形をファイルに保存"""
        solid_data = self._shapes_to_dict(solid_only=True)
        auxiliary_data = self._shapes_to_dict(solid_only=False)
        
        solid_path = os.path.join(save_dir, settings.solid_save_file)
        auxiliary_path = os.path.join(save_dir, settings.auxiliary_save_file)
        
        with open(solid_path, 'w', encoding='utf-8') as f:
            json.dump(solid_data, f, ensure_ascii=False, indent=2)
        
        with open(auxiliary_path, 'w', encoding='utf-8') as f:
            json.dump(auxiliary_data, f, ensure_ascii=False, indent=2)
    
    def load_from_files(self, save_dir: str):
        """ファイルから図形を読み込み"""
        solid_path = os.path.join(save_dir, settings.solid_save_file)
        auxiliary_path = os.path.join(save_dir, settings.auxiliary_save_file)
        
        if os.path.exists(solid_path):
            with open(solid_path, 'r', encoding='utf-8') as f:
                solid_data = json.load(f)
                self._load_shapes_from_dict(solid_data, is_solid=True)
        
        if os.path.exists(auxiliary_path):
            with open(auxiliary_path, 'r', encoding='utf-8') as f:
                auxiliary_data = json.load(f)
                self._load_shapes_from_dict(auxiliary_data, is_solid=False)
    
    def _shapes_to_dict(self, solid_only: bool) -> dict:
        """図形を辞書形式に変換"""
        if solid_only:
            lines = [l for l in self.lines if l.is_solid]
            arcs = [a for a in self.arcs if a.is_solid]
            vertices = [v for v in self.vertices if v.is_solid]
        else:
            lines = [l for l in self.lines if not l.is_solid]
            arcs = [a for a in self.arcs if not a.is_solid]
            vertices = [v for v in self.vertices if not v.is_solid]
        
        return {
            'lines': [
                {
                    'start': list(l.start),
                    'end': list(l.end),
                    'name': l.name
                }
                for l in lines
            ],
            'arcs': [
                {
                    'center': list(a.center),
                    'radius': a.radius,
                    'start_angle': a.start_angle,
                    'end_angle': a.end_angle,
                    'is_full_circle': a.is_full_circle,
                    'clockwise': a.clockwise,
                    'name': a.name
                }
                for a in arcs
            ],
            'vertices': [
                {
                    'x': v.x,
                    'y': v.y,
                    'type': v.vertex_type.name,
                    'name': v.name
                }
                for v in vertices
            ]
        }
    
    def _load_shapes_from_dict(self, data: dict, is_solid: bool):
        """辞書から図形を読み込み"""
        for line_data in data.get('lines', []):
            line = Line(
                start=tuple(line_data['start']),
                end=tuple(line_data['end']),
                name=line_data.get('name'),
                is_solid=is_solid
            )
            self.lines.append(line)
        
        for arc_data in data.get('arcs', []):
            arc = Arc(
                center=tuple(arc_data['center']),
                radius=arc_data['radius'],
                start_angle=arc_data['start_angle'],
                end_angle=arc_data['end_angle'],
                is_full_circle=arc_data['is_full_circle'],
                clockwise=arc_data['clockwise'],
                name=arc_data.get('name'),
                is_solid=is_solid
            )
            self.arcs.append(arc)
        
        for v_data in data.get('vertices', []):
            vertex = Vertex(
                x=v_data['x'],
                y=v_data['y'],
                vertex_type=VertexType[v_data['type']],
                name=v_data.get('name'),
                is_solid=is_solid
            )
            self.vertices.append(vertex)


# ============================================================================
# タッチ入力管理
# ============================================================================

class TouchState(Enum):
    """タッチの状態"""
    NONE = auto()
    TOUCHING = auto()
    SHORT_PRESS = auto()
    LONG_PRESS_PENDING = auto()
    LONG_PRESS_CONFIRMED = auto()


@dataclass
class TouchPoint:
    """タッチポイント情報"""
    finger_id: int
    start_pos: Tuple[float, float]
    current_pos: Tuple[float, float]
    start_time: float
    state: TouchState = TouchState.TOUCHING
    snapped: bool = False
    snapped_pos: Optional[Tuple[float, float]] = None
    beep_count: int = 0
    last_beep_time: float = 0
    last_stable_pos: Optional[Tuple[float, float]] = None  # 最後に安定していた位置
    last_move_time: float = 0  # 最後に大きく動いた時刻
    
    @property
    def pos(self) -> Tuple[float, float]:
        """スナップ位置があればそれを、なければ現在位置を返す"""
        return self.snapped_pos if self.snapped else self.current_pos
    
    def distance_moved(self) -> float:
        """開始位置からの移動距離"""
        dx = self.current_pos[0] - self.start_pos[0]
        dy = self.current_pos[1] - self.start_pos[1]
        return math.sqrt(dx * dx + dy * dy)
    
    def distance_from_stable(self) -> float:
        """安定位置からの移動距離"""
        if self.last_stable_pos is None:
            return 0
        dx = self.current_pos[0] - self.last_stable_pos[0]
        dy = self.current_pos[1] - self.last_stable_pos[1]
        return math.sqrt(dx * dx + dy * dy)


class TouchManager:
    """タッチ入力を管理するクラス"""
    
    def __init__(self, sound_manager: SoundManager, geometry_manager: GeometryManager):
        self.touches: Dict[int, TouchPoint] = {}
        self.sound = sound_manager
        self.geometry = geometry_manager
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        """タッチ開始"""
        now = time.time()
        self.touches[finger_id] = TouchPoint(
            finger_id=finger_id,
            start_pos=(x, y),
            current_pos=(x, y),
            start_time=now,
            last_beep_time=now,
            last_stable_pos=(x, y),
            last_move_time=now
        )
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        """タッチ移動"""
        if finger_id in self.touches:
            touch = self.touches[finger_id]
            old_pos = touch.current_pos
            touch.current_pos = (x, y)
            
            # 移動距離が閾値を超えたら安定位置を更新
            dx = x - old_pos[0]
            dy = y - old_pos[1]
            move_dist = math.sqrt(dx * dx + dy * dy)
            if move_dist > 5:  # 小さな動きはノイズとして無視
                touch.last_stable_pos = (x, y)
                touch.last_move_time = time.time()
    
    def on_touch_up(self, finger_id: int) -> Optional[TouchPoint]:
        """タッチ終了"""
        if finger_id in self.touches:
            touch = self.touches.pop(finger_id)
            return touch
        return None
    
    def get_touch(self, finger_id: int) -> Optional[TouchPoint]:
        """タッチポイントを取得"""
        return self.touches.get(finger_id)
    
    def get_all_touches(self) -> List[TouchPoint]:
        """全てのタッチポイントを取得"""
        return list(self.touches.values())
    
    def get_touch_count(self) -> int:
        """タッチ数を取得"""
        return len(self.touches)
    
    def update_long_press(self, touch: TouchPoint) -> bool:
        """長押し判定を更新。成立したらTrueを返す"""
        now = time.time()
        elapsed = now - touch.start_time
        
        # 移動チェック
        if touch.distance_moved() > settings.long_press_move_threshold:
            touch.state = TouchState.TOUCHING
            return False
        
        # 長押し成立チェック
        if elapsed >= settings.long_press_duration:
            if touch.state != TouchState.LONG_PRESS_CONFIRMED:
                touch.state = TouchState.LONG_PRESS_CONFIRMED
                return True
        else:
            touch.state = TouchState.LONG_PRESS_PENDING
            
            # ビープ音
            expected_beeps = int(elapsed / settings.long_press_beep_interval)
            if expected_beeps > touch.beep_count and touch.beep_count < 3:
                self.sound.play_beep()
                touch.beep_count += 1
                touch.last_beep_time = now
        
        return False
    
    def check_short_press(self, touch: TouchPoint) -> bool:
        """短押し（スナップ用）かどうかをチェック"""
        elapsed = time.time() - touch.start_time
        moved = touch.distance_moved()
        
        return (elapsed < settings.short_press_duration and 
                moved < settings.short_press_move_threshold)
    
    def try_snap(self, touch: TouchPoint) -> bool:
        """スナップを試行"""
        vertex = self.geometry.find_nearest_vertex(
            touch.current_pos[0], 
            touch.current_pos[1],
            settings.snap_search_radius
        )
        
        if vertex:
            touch.snapped = True
            touch.snapped_pos = vertex.pos
            self.sound.play_snap()
            return True
        
        return False
    
    def clear(self):
        """全てのタッチをクリア"""
        self.touches.clear()


# ============================================================================
# モード基底クラス
# ============================================================================

class Mode(ABC):
    """描画モードの基底クラス"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager):
        self.sound = sound
        self.geometry = geometry
        self.touch = touch
        self.reset()
    
    @abstractmethod
    def reset(self):
        """状態をリセット"""
        pass
    
    @abstractmethod
    def update(self):
        """毎フレーム更新"""
        pass
    
    @abstractmethod
    def on_touch_down(self, finger_id: int, x: float, y: float):
        """タッチ開始イベント"""
        pass
    
    @abstractmethod
    def on_touch_move(self, finger_id: int, x: float, y: float):
        """タッチ移動イベント"""
        pass
    
    @abstractmethod
    def on_touch_up(self, finger_id: int, x: float, y: float):
        """タッチ終了イベント"""
        pass
    
    @abstractmethod
    def draw(self, screen: pygame.Surface):
        """描画"""
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        """モード名"""
        pass


# ============================================================================
# 探索モード
# ============================================================================

class ExplorationMode(Mode):
    """探索モード（命名・削除機能付き）"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager,
                 get_user_mode: Callable[[], UserMode] = None,
                 get_current_touching: Callable[[], Tuple[Optional[Line], Optional[Arc]]] = None):
        self.get_user_mode = get_user_mode
        self.get_current_touching = get_current_touching
        self._naming_target: Optional[Any] = None
        self._naming_touch_id: Optional[int] = None
        # 削除機能用の状態
        self._delete_pending: bool = False
        self._delete_target: Optional[Any] = None
        self._delete_target_type: str = ""
        self._delete_target_info: str = ""  # 線の名前や長さ
        self._waiting_for_confirm: bool = False
        self._tap_count: int = 0
        self._first_tap_time: float = 0
        self._double_tap_timeout: float = 0.6  # ダブルタップ判定時間（秒）
        self._confirm_start_time: float = 0  # 削除確認開始時刻
        self._confirm_first_finger_id: Optional[int] = None  # 削除確認開始時の1本目の指ID
        self._first_finger_released: bool = False  # 1本目の指が離れたかどうか
        super().__init__(sound, geometry, touch)
    
    @property
    def name(self) -> str:
        return "探索モード"
    
    def reset(self):
        self._naming_target = None
        self._naming_touch_id = None
        self._delete_pending = False
        self._delete_target = None
        self._delete_target_type = ""
        self._delete_target_info = ""
        self._waiting_for_confirm = False
        self._tap_count = 0
        self._first_tap_time = 0
        self._confirm_start_time = 0
        self._confirm_first_finger_id = None
        self._first_finger_released = False
    
    def update(self):
        # 効果音・TTSはDrawingAppで共通処理されるため、ここでは命名機能と削除確認のタイムアウト処理
        
        # 削除確認中のダブルタップタイムアウト処理
        if self._waiting_for_confirm and self._tap_count == 1:
            elapsed = time.time() - self._first_tap_time
            if elapsed > self._double_tap_timeout:
                # タイムアウト - シングルタップとして処理（キャンセル）
                self.sound.speak_immediate("キャンセルしました")
                self._reset_delete_state()
        
        touches = self.touch.get_all_touches()
        
        if not touches:
            return
        
        # 教師モードでの命名機能（長押し）
        if self.get_user_mode and self.get_user_mode() == UserMode.TEACHER:
            for touch in touches:
                self._check_naming_long_press(touch)
    
    def _check_naming_long_press(self, touch: TouchPoint):
        """命名用長押しチェック"""
        if touch.distance_moved() > settings.long_press_move_threshold:
            self._naming_target = None
            self._naming_touch_id = None
            return
        
        elapsed = time.time() - touch.start_time
        if elapsed >= settings.naming_long_press_duration:
            if self._naming_touch_id != touch.finger_id:
                self._naming_touch_id = touch.finger_id
                # 命名対象を検索
                x, y = touch.pos
                vertex = self.geometry.find_nearest_vertex(x, y, settings.snap_search_radius)
                if vertex:
                    self._show_naming_dialog(vertex, "点")
                    return
                
                line = self.geometry.find_line_at(x, y)
                if line:
                    self._show_naming_dialog(line, "線")
                    return
                
                arc = self.geometry.find_arc_at(x, y)
                if arc:
                    self._show_naming_dialog(arc, "円")
    
    def _show_naming_dialog(self, target, target_type: str):
        """命名ダイアログを表示"""
        self.sound.speak(f"{target_type}に名前を付けます")
        
        # tkinterを使用してダイアログを表示
        try:
            import tkinter as tk
            from tkinter import simpledialog
            
            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)
            
            name = simpledialog.askstring("命名", f"{target_type}の名前を入力してください:", parent=root)
            
            if name:
                target.name = name
                self.sound.speak(f"{target_type}{name}と命名しました")
            
            root.destroy()
        except Exception as e:
            print(f"命名ダイアログエラー: {e}")
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_down(finger_id, x, y)
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_move(finger_id, x, y)
    
    def on_touch_up(self, finger_id: int, x: float, y: float):
        touch = self.touch.on_touch_up(finger_id)
        if self._naming_touch_id == finger_id:
            self._naming_touch_id = None
        
        # 削除確認中の処理
        if self._waiting_for_confirm:
            # 1本目の指（スプリットタップで離さなかった方）が離れたかチェック
            if finger_id == self._confirm_first_finger_id:
                self._first_finger_released = True
                # 1本目の指が離れても削除確認は継続（通常タップで削除/キャンセル可能）
                return
            
            # 確認開始後に始まった新しいタップのみをカウント
            # （確認前から触れていた指のリリースは無視）
            is_new_tap = (touch and 
                          self.touch.check_short_press(touch) and 
                          touch.start_time > self._confirm_start_time)
            
            if is_new_tap:
                now = time.time()
                if self._tap_count == 0:
                    # 最初のタップ
                    self._tap_count = 1
                    self._first_tap_time = now
                    # タイムアウトまで待機（updateで処理）
                else:
                    # 2回目のタップ
                    time_since_first = now - self._first_tap_time
                    if time_since_first < self._double_tap_timeout:
                        # ダブルタップ成功 - 削除実行
                        self._execute_delete()
                    else:
                        # タイムアウト後の新しいタップ - 新しい1回目として扱う
                        self._tap_count = 1
                        self._first_tap_time = now
            return
        
        # 1本目が線/弧/点に触れているときの2本目のスプリットタップで削除確認
        if touch and self.touch.check_short_press(touch):
            # まだ他の指が触れているかチェック
            remaining_touches = self.touch.get_all_touches()
            if len(remaining_touches) >= 1:
                # 残っている指のIDを取得（1本目の指）
                first_finger_id = remaining_touches[0].finger_id
                
                # 1本目が何かに触れているかチェック
                current_line = None
                current_arc = None
                if self.get_current_touching:
                    current_line, current_arc = self.get_current_touching()
                
                if current_line:
                    self._try_delete_confirm(current_line, "直線", first_finger_id)
                    return
                elif current_arc:
                    target_type = "円" if current_arc.is_full_circle else "弧"
                    self._try_delete_confirm(current_arc, target_type, first_finger_id)
                    return
                else:
                    # 線/弧がない場合は点を検索
                    # 残っている指（1本目）の位置で点を探す
                    for remaining_touch in remaining_touches:
                        vertex = self.geometry.find_nearest_vertex(
                            remaining_touch.current_pos[0],
                            remaining_touch.current_pos[1],
                            settings.snap_search_radius
                        )
                        if vertex:
                            vertex_type_name = {
                                VertexType.CENTER: "中心点",
                                VertexType.ENDPOINT: "端点",
                                VertexType.INTERSECTION: "交点",
                                VertexType.MEASUREMENT: "測定点"
                            }.get(vertex.vertex_type, "点")
                            self._try_delete_confirm(vertex, vertex_type_name, remaining_touch.finger_id)
                            return
            
            # 削除確認でない場合は通常のスナップ情報通知
            vertex = self.geometry.find_nearest_vertex(x, y, settings.snap_search_radius)
            if vertex:
                self.sound.play_snap()
                type_name = {
                    VertexType.ENDPOINT: "端点",
                    VertexType.INTERSECTION: "交点",
                    VertexType.CENTER: "中心点",
                    VertexType.MEASUREMENT: "測定点"
                }.get(vertex.vertex_type, "頂点")
                if vertex.name:
                    self.sound.speak(f"点{vertex.name}")
                else:
                    self.sound.speak(f"{type_name}があります")
    
    def _try_delete_confirm(self, target, target_type: str, first_finger_id: int = None):
        """削除確認を開始"""
        user_mode = UserMode.STUDENT
        if self.get_user_mode:
            user_mode = self.get_user_mode()
        
        # 線の情報を取得（名前→長さ→種類）
        target_info = self._get_target_info(target, target_type)
        
        # 実線は教師モードでのみ削除可能
        if target.is_solid and user_mode != UserMode.TEACHER:
            self.sound.speak_immediate(f"この{target_info}は削除できません")
            return
        
        # 削除確認状態に移行
        self._delete_pending = True
        self._delete_target = target
        self._delete_target_type = target_type
        self._delete_target_info = target_info
        self._waiting_for_confirm = True
        self._tap_count = 0
        self._first_tap_time = 0
        self._confirm_start_time = time.time()  # 確認開始時刻を記録
        self._confirm_first_finger_id = first_finger_id  # 1本目の指IDを記録
        self._first_finger_released = False  # 1本目の指がまだ触れている状態
        
        self.sound.speak_immediate(f"この{target_info}を削除しますか？削除はダブルタップ キャンセルはシングルタップ")
    
    def _get_target_info(self, target, target_type: str) -> str:
        """線の情報を取得（名前→長さ→種類）"""
        # 名前がある場合
        if target.name:
            return f"{target_type}{target.name}"
        
        # 長さを計算（直線の場合）
        if isinstance(target, Line):
            # 長さを計算 (start, endはTuple)
            dx = target.end[0] - target.start[0]
            dy = target.end[1] - target.start[1]
            length_px = math.sqrt(dx * dx + dy * dy)
            length_cm = length_px / settings.distance_unit_px
            return f"長さ{length_cm:.1f}センチの{target_type}"
        
        # 円弧の場合は半径を使用
        if isinstance(target, Arc):
            radius_cm = target.radius / settings.distance_unit_px
            if target.is_full_circle:
                return f"半径{radius_cm:.1f}センチの{target_type}"
            else:
                return f"半径{radius_cm:.1f}センチの{target_type}"
        
        # それ以外（フォールバック）
        return target_type
    
    def _execute_delete(self):
        """削除を実行"""
        if self._delete_target:
            target_info = self._delete_target_info
            if isinstance(self._delete_target, Line):
                self.geometry.delete_line(self._delete_target)
                self.sound.play_success()
                self.sound.speak_immediate(f"{target_info}を削除しました")
            elif isinstance(self._delete_target, Arc):
                self.geometry.delete_arc(self._delete_target)
                self.sound.play_success()
                self.sound.speak_immediate(f"{target_info}を削除しました")
            elif isinstance(self._delete_target, Vertex):
                if self.geometry.delete_vertex(self._delete_target):
                    self.sound.play_success()
                    self.sound.speak_immediate(f"{target_info}を削除しました")
                else:
                    self.sound.speak_immediate(f"{target_info}は図形に接続しているため削除できません")
        
        self._reset_delete_state()
    
    def _reset_delete_state(self):
        """削除状態をリセット"""
        self._delete_pending = False
        self._delete_target = None
        self._delete_target_type = ""
        self._delete_target_info = ""
        self._waiting_for_confirm = False
        self._tap_count = 0
        self._first_tap_time = 0
        self._confirm_start_time = 0
        self._confirm_first_finger_id = None
        self._first_finger_released = False
    
    def draw(self, screen: pygame.Surface):
        # タッチ位置を表示
        for touch in self.touch.get_all_touches():
            # 削除確認中は赤で表示
            if self._waiting_for_confirm:
                color = (255, 100, 100)
            else:
                color = (100, 100, 255)
            pygame.draw.circle(screen, color, 
                             (int(touch.current_pos[0]), int(touch.current_pos[1])), 15)


# ============================================================================
# 定規モード
# ============================================================================

class RulerState(Enum):
    """定規モードの状態"""
    IDLE = auto()
    FIRST_FINGER_WAITING = auto()   # 1本目の安定待ち
    FIRST_FINGER_PENDING = auto()   # 1本目の長押し判定中
    FIRST_FINGER_READY = auto()     # 1本目の長押し成功、2本目待ち
    SECOND_FINGER_WAITING = auto()  # 2本目の安定待ち
    SECOND_FINGER_PENDING = auto()  # 2本目の長押し判定中
    DRAWING_READY = auto()          # 両方長押し成功、移動待ち
    DRAWING = auto()                # 作図中


class RulerMode(Mode):
    """定規モード（外側作図対応）"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager,
                 get_user_mode: Callable[[], UserMode] = None):
        self.get_user_mode = get_user_mode
        super().__init__(sound, geometry, touch)
    
    @property
    def name(self) -> str:
        return "定規モード"
    
    def reset(self):
        self.state = RulerState.IDLE
        self.first_finger_id: Optional[int] = None
        self.second_finger_id: Optional[int] = None
        self.drawing_finger_id: Optional[int] = None
        self.base_finger_id: Optional[int] = None
        self.direction: Optional[Tuple[float, float]] = None
        self.draw_start_pos: Optional[Tuple[float, float]] = None
        self.current_draw_pos: Optional[Tuple[float, float]] = None
        self.base_pos: Optional[Tuple[float, float]] = None
        self.first_long_press_pos: Optional[Tuple[float, float]] = None
        self.second_long_press_pos: Optional[Tuple[float, float]] = None
        self.snapped_to_base: bool = False
        self.snapped_to_vertex: bool = False
        self.last_notified_length: int = -1
        self.base_snapped_pos: Optional[Tuple[float, float]] = None  # 基準指のスナップ位置
        self.base_finger_released: bool = False  # 基準指が離されたかどうか
        # 復帰モード用
        self.is_recovery_mode: bool = False  # 復帰モードフラグ
        self.last_recovery_beep: float = 0  # 復帰モード中のビープ音タイマー
        self.last_clock_update: float = 0  # クロックポジション更新タイマー
    
    def update(self):
        # 1本目の安定待ち
        if self.state == RulerState.FIRST_FINGER_WAITING:
            touch = self.touch.get_touch(self.first_finger_id)
            if touch:
                now = time.time()
                stable_duration = now - touch.last_move_time
                if stable_duration > 0.15:
                    self.state = RulerState.FIRST_FINGER_PENDING
                    touch.start_time = now
                    touch.start_pos = touch.current_pos
                    touch.beep_count = 0
        
        # 1本目の長押し判定
        elif self.state == RulerState.FIRST_FINGER_PENDING:
            touch = self.touch.get_touch(self.first_finger_id)
            if touch:
                if self.touch.update_long_press(touch):
                    self.first_long_press_pos = touch.pos
                    self.state = RulerState.FIRST_FINGER_READY
                    self.sound.speak("1本目を設定しました")
                elif touch.distance_moved() > settings.long_press_move_threshold:
                    self.state = RulerState.FIRST_FINGER_WAITING
                    touch.state = TouchState.TOUCHING
        
        # 2本目の安定待ち
        elif self.state == RulerState.SECOND_FINGER_WAITING:
            touch = self.touch.get_touch(self.second_finger_id)
            if touch:
                now = time.time()
                stable_duration = now - touch.last_move_time
                if stable_duration > 0.15:
                    self.state = RulerState.SECOND_FINGER_PENDING
                    touch.start_time = now
                    touch.start_pos = touch.current_pos
                    touch.beep_count = 0
        
        # 2本目の長押し判定
        elif self.state == RulerState.SECOND_FINGER_PENDING:
            touch = self.touch.get_touch(self.second_finger_id)
            if touch:
                if self.touch.update_long_press(touch):
                    self._start_drawing()
                elif touch.distance_moved() > settings.long_press_move_threshold:
                    self.state = RulerState.SECOND_FINGER_WAITING
                    touch.state = TouchState.TOUCHING
        
        # 作図中の補正
        elif self.state == RulerState.DRAWING:
            now = time.time()
            drawing_touch = self.touch.get_touch(self.drawing_finger_id)
            base_touch = self.touch.get_touch(self.base_finger_id)
            if drawing_touch and self.draw_start_pos:
                corrected = self._project_to_line(drawing_touch.current_pos)
                dx = corrected[0] - drawing_touch.current_pos[0]
                dy = corrected[1] - drawing_touch.current_pos[1]
                deviation = math.sqrt(dx * dx + dy * dy)
                
                # 復帰モード遷移判定
                if not self.is_recovery_mode:
                    # 通常モード中: 150px以上離れたら復帰モードへ
                    if deviation >= settings.compass_recovery_threshold:
                        self.is_recovery_mode = True
                        self.sound.play_recovery_warning()
                        # 直線の片側にいるか判定して通知
                        # 2Dで直線の左右を判定（外積の符号で判定）
                        if self.direction:
                            cross = self.direction[0] * dy - self.direction[1] * dx
                            if cross > 0:
                                self.sound.speak("右にそれました", interrupt=True)
                            else:
                                self.sound.speak("左にそれました", interrupt=True)
                        else:
                            self.sound.speak("直線からそれました", interrupt=True)
                        # 復帰モードビープのタイマー初期化（1秒後から開始）
                        self.last_recovery_beep = now
                        # クロックポジション更新タイマー初期化（読み上げ後から開始）
                        self.last_clock_update = now + 0.3
                else:
                    # 復帰モード中: 50px以内に入ったら通常モードへ
                    if deviation < settings.compass_normal_threshold:
                        self.is_recovery_mode = False
                        self.sound.play_recovery_return()
                        self.sound.speak("復帰しました", interrupt=True)
                    else:
                        # 復帰モード中: 1秒ごとにビープ音を再生
                        if now - self.last_recovery_beep >= 1.0:
                            self.sound.play_beep()
                            self.last_recovery_beep = now
                        
                        # 復帰モード中: クロックポジション誘導
                        if now - self.last_clock_update >= settings.clock_update_interval:
                            self._notify_clock_position(drawing_touch.current_pos, corrected)
                            self.last_clock_update = now
                
                # 作図位置を更新（復帰モード中も継続）
                # 基準指との距離をチェック（基準指がまだ触れている場合）
                if base_touch and not self.base_finger_released:
                    dist_to_base = math.sqrt(
                        (corrected[0] - base_touch.pos[0]) ** 2 +
                        (corrected[1] - base_touch.pos[1]) ** 2
                    )
                    if dist_to_base < settings.endpoint_snap_distance:
                        # 基準指に十分近い場合、基準指の位置を終点とする
                        self.current_draw_pos = base_touch.pos
                        self.snapped_to_base = True
                    else:
                        self.current_draw_pos = corrected
                        self.snapped_to_base = False
                elif self.base_finger_released and self.base_pos:
                    # 基準指が離された場合、保存された基準位置との距離をチェック
                    dist_to_base = math.sqrt(
                        (corrected[0] - self.base_pos[0]) ** 2 +
                        (corrected[1] - self.base_pos[1]) ** 2
                    )
                    if dist_to_base < settings.endpoint_snap_distance:
                        # 基準位置に十分近い場合、基準位置を終点とする
                        self.current_draw_pos = self.base_pos
                        self.snapped_to_base = True
                    else:
                        self.current_draw_pos = corrected
                        self.snapped_to_base = False
                else:
                    self.current_draw_pos = corrected
                    self.snapped_to_base = False
                
                # 長さを通知（整数cmに丸めた値、復帰モード中でない場合のみ）
                if not self.is_recovery_mode and not self.snapped_to_base:
                    length_px = math.sqrt(
                        (self.current_draw_pos[0] - self.draw_start_pos[0]) ** 2 +
                        (self.current_draw_pos[1] - self.draw_start_pos[1]) ** 2
                    )
                    length_cm = round(length_px / settings.distance_unit_px)
                    if length_cm != self.last_notified_length:
                        self.last_notified_length = length_cm
                        self.sound.speak_clock(f"{length_cm}センチ")
    
    def _start_drawing(self):
        """作図準備完了"""
        self.state = RulerState.DRAWING_READY
        self.sound.speak("作図を開始します")
        
        first_touch = self.touch.get_touch(self.first_finger_id)
        second_touch = self.touch.get_touch(self.second_finger_id)
        
        if first_touch and second_touch:
            # 長押し成功位置を記録
            self.second_long_press_pos = second_touch.pos
            
            # 方向ベクトルを計算
            p1 = self.first_long_press_pos or first_touch.pos
            p2 = self.second_long_press_pos
            
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            length = math.sqrt(dx * dx + dy * dy)
            
            if length > 0.001:
                self.direction = (dx / length, dy / length)
            else:
                self.direction = (1, 0)
            
            # 作図指判定のために開始位置をリセット
            first_touch.start_pos = first_touch.current_pos
            second_touch.start_pos = second_touch.current_pos
    
    def _project_to_line(self, pos: Tuple[float, float]) -> Tuple[float, float]:
        """位置を直線上に投影"""
        if not self.direction or not self.base_pos:
            return pos
        
        dx = pos[0] - self.base_pos[0]
        dy = pos[1] - self.base_pos[1]
        proj = dx * self.direction[0] + dy * self.direction[1]
        
        return (
            self.base_pos[0] + proj * self.direction[0],
            self.base_pos[1] + proj * self.direction[1]
        )
    
    def _notify_clock_position(self, current_pos: Tuple[float, float], target_pos: Tuple[float, float]):
        """復帰モード用クロックポジション誘導
        
        current_pos: 現在の作図指の位置
        target_pos: 理想直線上の最近点（投影位置）
        """
        # 作図指から理想直線上の最近点への方向角度を計算
        direction_angle = math.atan2(
            target_pos[1] - current_pos[1],
            target_pos[0] - current_pos[0]
        )
        
        # クロックポジションに変換
        # 12時 = 上 = -π/2 (画面座標系)
        # 3時 = 右 = 0
        # 6時 = 下 = π/2
        # 9時 = 左 = π
        
        # 角度を12時を0とした系に変換
        clock_angle = direction_angle + math.pi / 2  # 12時方向を0に
        
        # 0-2πに正規化
        while clock_angle < 0:
            clock_angle += 2 * math.pi
        while clock_angle >= 2 * math.pi:
            clock_angle -= 2 * math.pi
        
        # 角度を時計の位置に変換（時計回りに1-12）
        clock_position = int((clock_angle / (2 * math.pi)) * 12) + 1
        if clock_position > 12:
            clock_position -= 12
        if clock_position < 1:
            clock_position = 12
        
        self.sound.speak_clock(f"{clock_position}時")
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_down(finger_id, x, y)
        
        if self.state == RulerState.IDLE:
            self.first_finger_id = finger_id
            self.state = RulerState.FIRST_FINGER_WAITING
        
        elif self.state in [RulerState.FIRST_FINGER_WAITING, RulerState.FIRST_FINGER_PENDING]:
            # 2本目の指でスナップ（スプリットタップ）
            pass
        
        elif self.state == RulerState.FIRST_FINGER_READY:
            self.second_finger_id = finger_id
            self.state = RulerState.SECOND_FINGER_WAITING
        
        elif self.state in [RulerState.SECOND_FINGER_WAITING, RulerState.SECOND_FINGER_PENDING, RulerState.DRAWING_READY]:
            # 3本目の指でスナップ
            pass
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_move(finger_id, x, y)
        
        if self.state == RulerState.DRAWING_READY:
            first_touch = self.touch.get_touch(self.first_finger_id)
            second_touch = self.touch.get_touch(self.second_finger_id)
            
            first_moved = first_touch and first_touch.distance_moved() > settings.long_press_move_threshold
            second_moved = second_touch and second_touch.distance_moved() > settings.long_press_move_threshold
            
            if first_moved and not second_moved:
                self.drawing_finger_id = self.first_finger_id
                self.base_finger_id = self.second_finger_id
                self._begin_line_drawing()
            elif second_moved and not first_moved:
                self.drawing_finger_id = self.second_finger_id
                self.base_finger_id = self.first_finger_id
                self._begin_line_drawing()
    
    def _begin_line_drawing(self):
        """直線描画を開始"""
        self.state = RulerState.DRAWING
        
        base_touch = self.touch.get_touch(self.base_finger_id)
        drawing_touch = self.touch.get_touch(self.drawing_finger_id)
        
        if base_touch and drawing_touch:
            # 基準位置は長押し成功位置を使用（directionと整合性を保つ）
            if self.base_finger_id == self.first_finger_id:
                self.base_pos = self.first_long_press_pos
            else:
                self.base_pos = self.second_long_press_pos
            
            # 基準指のスナップ位置を保存
            if base_touch.snapped and base_touch.snapped_pos:
                self.base_snapped_pos = base_touch.snapped_pos
            else:
                self.base_snapped_pos = None
            
            # 動いた指の長押し成功位置を始点とする
            if self.drawing_finger_id == self.first_finger_id:
                self.draw_start_pos = self.first_long_press_pos
            else:
                self.draw_start_pos = self.second_long_press_pos
            self.current_draw_pos = self._project_to_line(drawing_touch.current_pos)
            self.snapped_to_base = False
            self.snapped_to_vertex = False
            self.last_notified_length = -1
            self.base_finger_released = False
            self.is_recovery_mode = False
            self.last_recovery_beep = 0
            self.last_clock_update = 0
    
    def on_touch_up(self, finger_id: int, x: float, y: float):
        touch = self.touch.on_touch_up(finger_id)
        
        # 1本目の長押し待ち中
        if self.state in [RulerState.FIRST_FINGER_WAITING, RulerState.FIRST_FINGER_PENDING]:
            if finger_id == self.first_finger_id:
                self.reset()
            elif touch and self.touch.check_short_press(touch):
                # スプリットタップで1本目をスナップ
                first_touch = self.touch.get_touch(self.first_finger_id)
                if first_touch and self.touch.try_snap(first_touch):
                    first_touch.start_pos = first_touch.snapped_pos
                    first_touch.start_time = time.time()
                    first_touch.beep_count = 0
                    self.state = RulerState.FIRST_FINGER_PENDING
        
        # 1本目の長押し成功後
        elif self.state == RulerState.FIRST_FINGER_READY:
            if finger_id == self.first_finger_id:
                self.reset()
        
        # 2本目の長押し待ち中
        elif self.state in [RulerState.SECOND_FINGER_WAITING, RulerState.SECOND_FINGER_PENDING]:
            if finger_id == self.second_finger_id:
                self.state = RulerState.FIRST_FINGER_READY
                self.second_finger_id = None
            elif finger_id == self.first_finger_id:
                self.reset()
            elif touch and self.touch.check_short_press(touch):
                # スプリットタップで2本目をスナップ
                second_touch = self.touch.get_touch(self.second_finger_id)
                if second_touch and self.touch.try_snap(second_touch):
                    second_touch.start_pos = second_touch.snapped_pos
                    second_touch.start_time = time.time()
                    second_touch.beep_count = 0
                    self.state = RulerState.SECOND_FINGER_PENDING
        
        # 作図準備完了後
        elif self.state == RulerState.DRAWING_READY:
            if finger_id in [self.first_finger_id, self.second_finger_id]:
                self.sound.play_failure()
                self.sound.speak("作図がキャンセルされました")
                self.reset()
            elif touch and self.touch.check_short_press(touch):
                # スプリットタップでスナップ（方向再計算）
                second_touch = self.touch.get_touch(self.second_finger_id)
                if second_touch and self.touch.try_snap(second_touch):
                    self.second_long_press_pos = second_touch.snapped_pos
                    first_touch = self.touch.get_touch(self.first_finger_id)
                    if first_touch:
                        p1 = self.first_long_press_pos or first_touch.pos
                        p2 = self.second_long_press_pos
                        dx = p2[0] - p1[0]
                        dy = p2[1] - p1[1]
                        length = math.sqrt(dx * dx + dy * dy)
                        if length > 0.001:
                            self.direction = (dx / length, dy / length)
        
        # 作図中
        elif self.state == RulerState.DRAWING:
            if finger_id == self.drawing_finger_id:
                # 作図指が離された場合、直線を確定
                self._complete_line()
            elif finger_id == self.base_finger_id:
                # 基準指が離された場合、現在の基準位置を保存して作図を継続
                base_touch = self.touch.get_touch(self.base_finger_id)
                if base_touch:
                    self.base_pos = base_touch.pos
                    if base_touch.snapped and base_touch.snapped_pos:
                        self.base_snapped_pos = base_touch.snapped_pos
                self.base_finger_released = True
    
    def _complete_line(self):
        """直線を確定"""
        if self.draw_start_pos and self.current_draw_pos:
            end_pos = self.current_draw_pos
            
            # 基準指へのスナップ（既にsnapped_to_baseで判定済み）
            if self.snapped_to_base:
                # 基準指側でスナップしている場合はスナップ位置を使用
                if self.base_snapped_pos:
                    end_pos = self.base_snapped_pos
                else:
                    # スナップしていない場合は長さを整数cmに丸める
                    end_pos = self._round_to_nice_length(self.draw_start_pos, end_pos)
            # 頂点へのスナップチェック
            elif not self.snapped_to_vertex:
                # 頂点スナップを試みる
                vertex = self.geometry.find_nearest_vertex(
                    end_pos[0], end_pos[1], settings.snap_search_radius
                )
                if vertex:
                    end_pos = vertex.pos
                    self.snapped_to_vertex = True
                else:
                    # スナップしない場合は長さを整数cmに丸める
                    end_pos = self._round_to_nice_length(self.draw_start_pos, end_pos)
            
            self.current_draw_pos = end_pos
            
            # ユーザーモードに応じて実線/補助線を決定
            is_solid = True
            if self.get_user_mode:
                is_solid = (self.get_user_mode() == UserMode.TEACHER)
            
            # 直線を追加
            line = Line(start=self.draw_start_pos, end=self.current_draw_pos, is_solid=is_solid)
            self.geometry.add_line(line)
            
            # 長さを通知
            length_px = math.sqrt(
                (self.current_draw_pos[0] - self.draw_start_pos[0]) ** 2 +
                (self.current_draw_pos[1] - self.draw_start_pos[1]) ** 2
            )
            length_cm = round(length_px / settings.distance_unit_px)
            
            # 実線のみ「実線」と読み上げ、補助線は読み上げない
            self.sound.play_success()
            if is_solid:
                self.sound.speak(f"{length_cm}センチの実線 作図完了")
            else:
                self.sound.speak(f"{length_cm}センチ 作図完了")
        
        self.reset()
    
    def _round_to_nice_length(self, start: Tuple[float, float], end: Tuple[float, float]) -> Tuple[float, float]:
        """長さを整数cmに丸める"""
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        current_length = math.sqrt(dx * dx + dy * dy)
        
        if current_length < 0.001:
            return end
        
        # 整数cmに丸める
        target_length_cm = round(current_length / settings.distance_unit_px)
        target_length_px = target_length_cm * settings.distance_unit_px
        
        # 方向を維持して長さを調整
        scale = target_length_px / current_length
        new_end = (
            start[0] + dx * scale,
            start[1] + dy * scale
        )
        return new_end
    
    def draw(self, screen: pygame.Surface):
        # タッチ位置を表示
        for touch in self.touch.get_all_touches():
            color = (100, 255, 100) if touch.snapped else (100, 100, 255)
            pos = (int(touch.pos[0]), int(touch.pos[1]))
            pygame.draw.circle(screen, color, pos, 15)
        
        # 作図中の線を表示
        if self.state == RulerState.DRAWING and self.draw_start_pos and self.current_draw_pos:
            pygame.draw.line(
                screen,
                settings.line_color,
                (int(self.draw_start_pos[0]), int(self.draw_start_pos[1])),
                (int(self.current_draw_pos[0]), int(self.current_draw_pos[1])),
                settings.line_width
            )


# ============================================================================
# コンパスモード
# ============================================================================

class CompassState(Enum):
    """コンパスモードの状態"""
    IDLE = auto()
    CENTER_WAITING = auto()   # 中心の安定待ち
    CENTER_PENDING = auto()   # 中心の長押し判定中
    CENTER_SET = auto()
    RADIUS_EXPLORING = auto()
    RADIUS_PENDING = auto()
    DRAWING = auto()
    CIRCLE_COMPLETE = auto()


class CompassMode(Mode):
    """コンパスモード"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager,
                 get_user_mode: Callable[[], UserMode] = None):
        self.get_user_mode = get_user_mode
        super().__init__(sound, geometry, touch)
    
    @property
    def name(self) -> str:
        return "コンパスモード"
    
    def reset(self):
        self.state = CompassState.IDLE
        self.center_finger_id: Optional[int] = None
        self.radius_finger_id: Optional[int] = None
        self.center: Optional[Tuple[float, float]] = None
        self.radius: float = 0
        self.start_angle: float = 0
        self.current_angle: float = 0
        self.total_angle: float = 0  # 絶対値の累積（一周判定用）
        self.signed_total_angle: float = 0  # 符号付き累積（方向判定用）
        self.last_angle: float = 0
        self.clockwise: bool = True
        self.last_clock_update: float = 0
        self.last_notified_distance: int = -1
        self.drawing_started: bool = False
        self.radius_snapped: bool = False
        self.is_recovery_mode: bool = False  # 復帰モードフラグ
        self.last_recovery_beep: float = 0  # 復帰モード中のビープ音タイマー
    
    def update(self):
        now = time.time()
        
        if self.state == CompassState.IDLE:
            # IDLE状態では何もしない
            pass
        
        # 中心の安定待ち
        elif self.state == CompassState.CENTER_WAITING:
            center_touch = self.touch.get_touch(self.center_finger_id)
            if center_touch:
                now = time.time()
                stable_duration = now - center_touch.last_move_time
                if stable_duration > 0.15:
                    self.state = CompassState.CENTER_PENDING
                    center_touch.start_time = now
                    center_touch.start_pos = center_touch.current_pos
                    center_touch.beep_count = 0
        
        # 中心の長押し判定
        elif self.state == CompassState.CENTER_PENDING:
            center_touch = self.touch.get_touch(self.center_finger_id)
            if center_touch:
                if self.touch.update_long_press(center_touch):
                    self.center = center_touch.pos
                    self.state = CompassState.CENTER_SET
                    self.sound.speak("中心を設定しました")
                elif center_touch.distance_moved() > settings.long_press_move_threshold:
                    self.state = CompassState.CENTER_WAITING
                    center_touch.state = TouchState.TOUCHING
        
        elif self.state == CompassState.RADIUS_EXPLORING:
            # 半径探索中
            radius_touch = self.touch.get_touch(self.radius_finger_id)
            if radius_touch:
                # 距離通知（スナップされていない場合のみ）
                if not self.radius_snapped and self.center:
                    dist_px = math.sqrt(
                        (radius_touch.current_pos[0] - self.center[0]) ** 2 +
                        (radius_touch.current_pos[1] - self.center[1]) ** 2
                    )
                    dist_cm = round(dist_px / settings.distance_unit_px)
                    
                    if dist_cm != self.last_notified_distance:
                        self.last_notified_distance = dist_cm
                        self.sound.speak_clock(f"{dist_cm}センチ")
                
                # 安定したら長押し判定に移行（定規モードと同様の処理）
                now = time.time()
                stable_duration = now - radius_touch.last_move_time
                if stable_duration > 0.15:  # 0.15秒間大きな動きがなければ安定と判定
                    self.state = CompassState.RADIUS_PENDING
                    radius_touch.start_time = now
                    radius_touch.start_pos = radius_touch.current_pos
                    radius_touch.beep_count = 0
        
        elif self.state == CompassState.RADIUS_PENDING:
            # 2本目の長押し判定
            radius_touch = self.touch.get_touch(self.radius_finger_id)
            if radius_touch:
                if self.touch.update_long_press(radius_touch):
                    self._start_drawing()
                elif radius_touch.distance_moved() > settings.long_press_move_threshold:
                    # 動いたので探索に戻る
                    self.state = CompassState.RADIUS_EXPLORING
                    self.radius_snapped = False
                    radius_touch.state = TouchState.TOUCHING
                    radius_touch.start_time = time.time()
                    radius_touch.last_move_time = time.time()  # 安定性チェック用にリセット
                    radius_touch.beep_count = 0
        
        elif self.state == CompassState.DRAWING:
            # 描画中の誘導
            radius_touch = self.touch.get_touch(self.radius_finger_id)
            if radius_touch and self.center:
                current_pos = radius_touch.current_pos
                
                # 現在位置の円からの距離をチェック
                dist_from_center = math.sqrt(
                    (current_pos[0] - self.center[0]) ** 2 +
                    (current_pos[1] - self.center[1]) ** 2
                )
                deviation = abs(dist_from_center - self.radius)
                
                # 復帰モード遷移判定
                if not self.is_recovery_mode:
                    # 通常モード中: 150px以上離れたら復帰モードへ
                    if deviation >= settings.compass_recovery_threshold:
                        self.is_recovery_mode = True
                        self.sound.play_recovery_warning()
                        # 内側か外側かを判定してTTS再生
                        if dist_from_center < self.radius:
                            self.sound.speak("内側にそれました", interrupt=True)
                        else:
                            self.sound.speak("外側にそれました", interrupt=True)
                        # 読み上げ完了まで次のクロックポジションを遅延
                        # 「内側にそれました」は約0.8秒なので、interval(0.5)を引いて調整
                        self.last_clock_update = now + 0.3
                        # 復帰モードビープのタイマー初期化（1秒後から開始）
                        self.last_recovery_beep = now
                else:
                    # 復帰モード中: 50px以内に入ったら通常モードへ
                    if deviation < settings.compass_normal_threshold:
                        self.is_recovery_mode = False
                        self.sound.play_recovery_return()
                        self.sound.speak("復帰しました", interrupt=True)
                        # 読み上げ完了まで次のクロックポジションを遅延
                        # 「復帰しました」は約0.6秒なので、interval(0.5)を引いて調整
                        self.last_clock_update = now + 0.1
                    else:
                        # 復帰モード中: 1秒ごとにビープ音を再生
                        if now - self.last_recovery_beep >= 1.0:
                            self.sound.play_beep()
                            self.last_recovery_beep = now
                
                # 現在角度を計算
                new_angle = math.atan2(
                    current_pos[1] - self.center[1],
                    current_pos[0] - self.center[0]
                )
                
                # 角度の差分を計算
                angle_diff = new_angle - self.last_angle
                
                # -π〜πに正規化
                while angle_diff > math.pi:
                    angle_diff -= 2 * math.pi
                while angle_diff < -math.pi:
                    angle_diff += 2 * math.pi
                
                # 累積角度を更新
                self.total_angle += abs(angle_diff)
                self.signed_total_angle += angle_diff
                
                # 方向を累積角度の符号で判定
                # 画面座標系（Y軸下向き）では、正の累積 = 時計回り
                if abs(self.signed_total_angle) > 0.2:  # ある程度移動してから判定
                    self.clockwise = (self.signed_total_angle > 0)
                
                self.last_angle = new_angle
                self.current_angle = new_angle
                
                # 一周チェック（符号付き累積角度で判定し、往復による誤判定を防ぐ）
                if abs(self.signed_total_angle) >= 2 * math.pi and self.state != CompassState.CIRCLE_COMPLETE:
                    self.state = CompassState.CIRCLE_COMPLETE
                    self.sound.play_complete_circle()
                    self.sound.speak("指を離すと円を作図します")
                
                # クロックポジション誘導（一周前のみ）
                if self.state == CompassState.DRAWING:
                    if now - self.last_clock_update >= settings.clock_update_interval:
                        self._notify_clock_position(dist_from_center)
                        self.last_clock_update = now
    
    def _start_drawing(self):
        """描画を開始"""
        radius_touch = self.touch.get_touch(self.radius_finger_id)
        if radius_touch and self.center:
            start_pos = radius_touch.pos
            
            raw_radius = math.sqrt(
                (start_pos[0] - self.center[0]) ** 2 +
                (start_pos[1] - self.center[1]) ** 2
            )
            
            # 半径を整数cmに丸める
            radius_cm = round(raw_radius / settings.distance_unit_px)
            
            # 半径0は作図できない
            if radius_cm <= 0:
                self.sound.play_failure()
                self.sound.speak("半径が0のため作図できません。中心から離れてください。")
                # 半径探索状態に戻す
                self.state = CompassState.RADIUS_EXPLORING
                self.radius_snapped = False
                radius_touch.state = TouchState.TOUCHING
                radius_touch.start_time = time.time()
                radius_touch.beep_count = 0
                return
            
            self.radius = radius_cm * settings.distance_unit_px
            
            self.start_angle = math.atan2(
                start_pos[1] - self.center[1],
                start_pos[0] - self.center[0]
            )
            self.current_angle = self.start_angle
            self.last_angle = self.start_angle
            self.total_angle = 0
            self.signed_total_angle = 0
            self.clockwise = True  # 初期値（すぐに実際の方向で上書きされる）
            self.last_clock_update = time.time()
            
            self.state = CompassState.DRAWING
            self.drawing_started = True
            self.sound.speak(f"半径{radius_cm}センチで作図を開始します")
    
    def _draw_arc_points(self, screen: pygame.Surface, center: Tuple[float, float],
                         radius: float, start_angle: float, end_angle: float,
                         clockwise: bool, color: Tuple[int, int, int], width: int):
        """弧をポイント列で描画"""
        # 角度差を計算
        if clockwise:
            # 時計回り：角度が増加
            angle_diff = end_angle - start_angle
            while angle_diff < 0:
                angle_diff += 2 * math.pi
        else:
            # 反時計回り：角度が減少
            angle_diff = start_angle - end_angle
            while angle_diff < 0:
                angle_diff += 2 * math.pi
        
        # ポイント数を決定（弧の長さに比例）
        num_points = max(int(abs(angle_diff) * radius / 5), 10)
        
        points = []
        for i in range(num_points + 1):
            t = i / num_points
            if clockwise:
                angle = start_angle + t * angle_diff
            else:
                angle = start_angle - t * angle_diff
            
            x = center[0] + radius * math.cos(angle)
            y = center[1] + radius * math.sin(angle)
            points.append((int(x), int(y)))
        
        if len(points) >= 2:
            pygame.draw.lines(screen, color, False, points, width)
    
    def _notify_clock_position(self, dist_from_center: float):
        """クロックポジションを通知（進むべき方向を指示）
        
        通常モード: 円周上の進行方向先（弧長 = 半径の10%）の点への角度
        復帰モード: 
            - 円の内側にいる場合: 中心から作図指の角度
            - 円の外側にいる場合: 作図指から中心の角度
        """
        if not self.center:
            return
        
        radius_touch = self.touch.get_touch(self.radius_finger_id)
        if not radius_touch:
            return
        
        current_pos = radius_touch.current_pos
        
        # 中心から見た現在の指の角度
        angle_from_center = math.atan2(
            current_pos[1] - self.center[1],
            current_pos[0] - self.center[0]
        )
        
        if self.is_recovery_mode:
            # 復帰モード
            if dist_from_center < self.radius:
                # 円の内側にいる場合: 中心から作図指への角度（外に出る方向）
                direction_angle = angle_from_center
            else:
                # 円の外側にいる場合: 作図指から中心への角度（内に戻る方向）
                direction_angle = math.atan2(
                    self.center[1] - current_pos[1],
                    self.center[0] - current_pos[0]
                )
        else:
            # 通常モード: 進行方向先の点への角度を計算
            # 円周上で現在位置から弧長 = 半径の10% だけ先の点を求める
            # 弧長 = radius * angle_offset なので、angle_offset = 0.1 ラジアン
            angle_offset = 0.1  # 半径の10%に相当する角度オフセット
            
            if self.clockwise:
                # 時計回り: 角度が増える方向
                target_angle = angle_from_center + angle_offset
            else:
                # 反時計回り: 角度が減る方向
                target_angle = angle_from_center - angle_offset
            
            # 円周上の目標点の座標を計算
            target_x = self.center[0] + self.radius * math.cos(target_angle)
            target_y = self.center[1] + self.radius * math.sin(target_angle)
            
            # 作図指からその目標点への角度
            direction_angle = math.atan2(
                target_y - current_pos[1],
                target_x - current_pos[0]
            )
        
        # クロックポジションに変換
        # 12時 = 上 = -π/2 (画面座標系)
        # 3時 = 右 = 0
        # 6時 = 下 = π/2
        # 9時 = 左 = π
        
        # 角度を12時を0とした系に変換
        # 画面座標系で -π/2 が上なので、それを基準に
        clock_angle = direction_angle + math.pi / 2  # 12時方向を0に
        
        # 0-2πに正規化
        while clock_angle < 0:
            clock_angle += 2 * math.pi
        while clock_angle >= 2 * math.pi:
            clock_angle -= 2 * math.pi
        
        # 角度を時計の位置に変換（時計回りに1-12）
        clock_position = int((clock_angle / (2 * math.pi)) * 12) + 1
        if clock_position > 12:
            clock_position -= 12
        if clock_position < 1:
            clock_position = 12
        
        self.sound.speak_clock(f"{clock_position}時")
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_down(finger_id, x, y)
        
        if self.state == CompassState.IDLE:
            if self.center_finger_id is None:
                # 1本目の指
                self.center_finger_id = finger_id
                self.state = CompassState.CENTER_WAITING
            # 2本目以降はスナップ用（on_touch_upで処理）
        
        elif self.state in [CompassState.CENTER_WAITING, CompassState.CENTER_PENDING]:
            # 2本目以降はスナップ用（on_touch_upで処理）
            pass
        
        elif self.state == CompassState.CENTER_SET:
            self.radius_finger_id = finger_id
            self.state = CompassState.RADIUS_EXPLORING
            self.last_notified_distance = -1
            # 安定性チェック用に現在時刻を記録
            radius_touch = self.touch.get_touch(finger_id)
            if radius_touch:
                radius_touch.last_move_time = time.time()
        
        elif self.state in [CompassState.RADIUS_EXPLORING, CompassState.RADIUS_PENDING]:
            # スナップ用の3本目
            pass
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_move(finger_id, x, y)
        # RADIUS_EXPLORING → RADIUS_PENDING の遷移はupdate()で行う（静止時も判定するため）
    
    def on_touch_up(self, finger_id: int, x: float, y: float):
        touch = self.touch.on_touch_up(finger_id)
        
        if self.state == CompassState.IDLE:
            if finger_id == self.center_finger_id:
                # 1本目が離れた（失敗）
                self.reset()
        
        # 中心の長押し待ち中
        elif self.state in [CompassState.CENTER_WAITING, CompassState.CENTER_PENDING]:
            if finger_id == self.center_finger_id:
                # 1本目が離れた（失敗）
                self.reset()
            elif touch and self.touch.check_short_press(touch):
                # スプリットタップで1本目をスナップ
                center_touch = self.touch.get_touch(self.center_finger_id)
                if center_touch and self.touch.try_snap(center_touch):
                    # スナップ成功：タイマーをリセットして長押し判定を続行
                    center_touch.start_pos = center_touch.snapped_pos
                    center_touch.start_time = time.time()
                    center_touch.beep_count = 0
                    self.state = CompassState.CENTER_PENDING
        
        elif self.state == CompassState.CENTER_SET:
            if finger_id == self.center_finger_id:
                # 中心設定後に1本目が離れた（失敗）
                self.reset()
        
        elif self.state in [CompassState.RADIUS_EXPLORING, CompassState.RADIUS_PENDING]:
            if finger_id == self.radius_finger_id:
                # 2本目が離れた
                self.state = CompassState.CENTER_SET
                self.radius_finger_id = None
                self.radius_snapped = False
            elif finger_id == self.center_finger_id:
                # 1本目が離れた（定規モードと同様に失敗音なしでリセット）
                self.reset()
            elif touch and self.touch.check_short_press(touch):
                # スプリットタップで2本目をスナップ
                radius_touch = self.touch.get_touch(self.radius_finger_id)
                if radius_touch and self.touch.try_snap(radius_touch):
                    self.radius_snapped = True
                    self.state = CompassState.RADIUS_PENDING
                    radius_touch.start_time = time.time()
                    radius_touch.start_pos = radius_touch.snapped_pos
                    radius_touch.beep_count = 0
        
        elif self.state in [CompassState.DRAWING, CompassState.CIRCLE_COMPLETE]:
            if finger_id == self.radius_finger_id:
                # 復帰モード中に離れた場合は失敗
                if self.is_recovery_mode:
                    self.sound.play_failure()
                    self.sound.speak("作図に失敗しました")
                    self.reset()
                else:
                    # 描画完了
                    self._complete_arc()
    
    def _complete_arc(self):
        """円弧/円を確定"""
        global DRAW_CENTER_POINT
        if self.center and self.radius > 0:
            is_full = self.state == CompassState.CIRCLE_COMPLETE
            
            # ユーザーモードに応じて実線/補助線を決定
            is_solid = True
            if self.get_user_mode:
                is_solid = (self.get_user_mode() == UserMode.TEACHER)
            
            arc = Arc(
                center=self.center,
                radius=self.radius,
                start_angle=self.start_angle,
                end_angle=self.current_angle,
                is_full_circle=is_full,
                clockwise=self.clockwise,
                is_solid=is_solid
            )
            
            self.geometry.add_arc(arc, draw_center=DRAW_CENTER_POINT)
            
            # 実線のみ「実線の」と読み上げ、補助線は読み上げない
            self.sound.play_success()
            if is_solid:
                self.sound.speak("実線の作図が完了しました")
            else:
                self.sound.speak("作図が完了しました")
        
        self.reset()
    
    def draw(self, screen: pygame.Surface):
        # タッチ位置を表示
        for touch in self.touch.get_all_touches():
            color = (100, 255, 100) if touch.snapped else (100, 100, 255)
            pos = (int(touch.pos[0]), int(touch.pos[1]))
            pygame.draw.circle(screen, color, pos, 15)
        
        # 中心を表示
        if self.center and self.state != CompassState.IDLE:
            pygame.draw.circle(screen, settings.center_color,
                             (int(self.center[0]), int(self.center[1])), 10)
        
        # 仮の円を表示
        if self.state in [CompassState.RADIUS_EXPLORING, CompassState.RADIUS_PENDING]:
            radius_touch = self.touch.get_touch(self.radius_finger_id)
            if radius_touch and self.center:
                temp_radius = math.sqrt(
                    (radius_touch.pos[0] - self.center[0]) ** 2 +
                    (radius_touch.pos[1] - self.center[1]) ** 2
                )
                pygame.draw.circle(screen, (80, 80, 100),
                                 (int(self.center[0]), int(self.center[1])),
                                 int(temp_radius), 2)
        
        # 描画中の弧を表示
        if self.state in [CompassState.DRAWING, CompassState.CIRCLE_COMPLETE]:
            if self.center and self.radius > 0:
                if self.state == CompassState.CIRCLE_COMPLETE:
                    pygame.draw.circle(screen, settings.arc_color,
                                     (int(self.center[0]), int(self.center[1])),
                                     int(self.radius), settings.line_width)
                else:
                    # 弧をポイント列で描画（pygame.draw.arcの挙動が複雑なため）
                    self._draw_arc_points(screen, self.center, self.radius,
                                        self.start_angle, self.current_angle, self.clockwise,
                                        settings.arc_color, settings.line_width)


# ============================================================================
# 削除モード
# ============================================================================

class DeleteMode(Mode):
    """削除モード"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager,
                 get_user_mode: Callable[[], UserMode] = None):
        self.get_user_mode = get_user_mode
        super().__init__(sound, geometry, touch)
    
    @property
    def name(self) -> str:
        return "削除モード"
    
    def reset(self):
        self._pending_touch_id: Optional[int] = None
    
    def update(self):
        # 長押し判定
        for touch in self.touch.get_all_touches():
            if self.touch.update_long_press(touch):
                self._try_delete(touch.pos)
                # 長押し成功後はタッチをリセット
                touch.state = TouchState.TOUCHING
                touch.start_time = time.time()
                touch.beep_count = 0
    
    def _try_delete(self, pos: Tuple[float, float]):
        """削除を試行"""
        user_mode = UserMode.STUDENT
        if self.get_user_mode:
            user_mode = self.get_user_mode()
        x, y = pos
        
        # 線の検索
        line = self.geometry.find_line_at(x, y)
        if line:
            if line.is_solid and user_mode != UserMode.TEACHER:
                self.sound.speak("実線は教師モードでのみ削除できます")
                return
            self.geometry.delete_line(line)
            self.sound.play_success()
            # 実線のみ「実線」と読み上げ
            if line.is_solid:
                self.sound.speak("実線を削除しました")
            else:
                self.sound.speak("線を削除しました")
            return
        
        # 弧の検索
        arc = self.geometry.find_arc_at(x, y)
        if arc:
            if arc.is_solid and user_mode != UserMode.TEACHER:
                self.sound.speak("実線の円は教師モードでのみ削除できます")
                return
            self.geometry.delete_arc(arc)
            self.sound.play_success()
            # 実線のみ「実線の円」と読み上げ
            if arc.is_solid:
                self.sound.speak("実線の円を削除しました")
            else:
                self.sound.speak("円を削除しました")
            return
        
        # 点の検索（中心点・端点・交点）
        vertex = self.geometry.find_nearest_vertex(x, y, settings.snap_search_radius)
        if vertex:
            # 実線の点は教師モードでのみ削除可能
            if vertex.is_solid and user_mode != UserMode.TEACHER:
                self.sound.speak("実線の点は教師モードでのみ削除できます")
                return
            
            # 点の種類を取得
            vertex_type_name = {
                VertexType.CENTER: "中心点",
                VertexType.ENDPOINT: "端点",
                VertexType.INTERSECTION: "交点",
                VertexType.MEASUREMENT: "測定点"
            }.get(vertex.vertex_type, "点")
            
            # 削除を試行
            if self.geometry.delete_vertex(vertex):
                self.sound.play_success()
                if vertex.is_solid:
                    self.sound.speak(f"実線の{vertex_type_name}を削除しました")
                else:
                    self.sound.speak(f"{vertex_type_name}を削除しました")
            else:
                # 接続する図形があるため削除できない
                self.sound.speak(f"この{vertex_type_name}は図形に接続しているため削除できません")
            return
        
        self.sound.speak("削除する図形が見つかりません")
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_down(finger_id, x, y)
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_move(finger_id, x, y)
    
    def on_touch_up(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_up(finger_id)
    
    def draw(self, screen: pygame.Surface):
        # タッチ位置を表示（赤で削除モードを示す）
        for touch in self.touch.get_all_touches():
            pygame.draw.circle(screen, (255, 100, 100), 
                             (int(touch.current_pos[0]), int(touch.current_pos[1])), 15)


# ============================================================================
# 分度器モード
# ============================================================================

class ProtractorState(Enum):
    """分度器モードの状態"""
    IDLE = auto()
    AXIS_PENDING = auto()      # 1本目の長押し判定中
    AXIS_SET = auto()          # 軸設定完了、2本目待ち
    ANGLE_EXPLORING = auto()   # 2本目で角度探索中
    ANGLE_PENDING = auto()     # 2本目の長押し判定中


class ProtractorMode(Mode):
    """分度器モード（角度測定・点作図）"""
    
    def __init__(self, sound: SoundManager, geometry: GeometryManager, touch: TouchManager,
                 get_user_mode: Callable[[], UserMode] = None):
        self.get_user_mode = get_user_mode
        super().__init__(sound, geometry, touch)
    
    @property
    def name(self) -> str:
        return "分度器モード"
    
    def reset(self):
        self.state = ProtractorState.IDLE
        self.axis_finger_id: Optional[int] = None
        self.angle_finger_id: Optional[int] = None
        self.axis_pos: Optional[Tuple[float, float]] = None
        self.current_angle: float = 0  # 現在の角度（度）
        self.last_notified_angle: int = -1  # 最後に通知した角度
        self.adjusted_pos: Optional[Tuple[float, float]] = None  # 調整後の位置
        self.axis_snapped: bool = False  # 軸がスナップされているか
        self.first_finger_released: bool = False  # 2本目がある状態で1本目が離れたか
    
    def _calculate_angle(self, axis_pos: Tuple[float, float], target_pos: Tuple[float, float]) -> float:
        """軸から目標への角度を計算（度、単位円方式）
        
        画面座標系（Y軸下向き）で、右が0度、反時計回りに増加
        """
        dx = target_pos[0] - axis_pos[0]
        dy = target_pos[1] - axis_pos[1]
        
        # atan2で角度を計算（ラジアン）
        # 画面座標系ではY軸が下向きなので、dyを反転して標準的な数学座標系に変換
        angle_rad = math.atan2(-dy, dx)
        
        # ラジアンを度に変換（0-360度）
        angle_deg = math.degrees(angle_rad)
        if angle_deg < 0:
            angle_deg += 360
        
        return angle_deg
    
    def _round_angle(self, angle: float) -> int:
        """角度を設定された刻みに丸める"""
        step = settings.protractor_angle_step
        return round(angle / step) * step
    
    def _adjust_position(self, axis_pos: Tuple[float, float], target_pos: Tuple[float, float], 
                        rounded_angle: int) -> Tuple[float, float]:
        """角度を丸めた後の座標を計算
        
        元の距離を保ちつつ、丸めた角度の位置に調整
        """
        # 元の距離を計算
        dx = target_pos[0] - axis_pos[0]
        dy = target_pos[1] - axis_pos[1]
        distance = math.sqrt(dx * dx + dy * dy)
        
        if distance < 0.001:
            return target_pos
        
        # 丸めた角度をラジアンに変換
        angle_rad = math.radians(rounded_angle)
        
        # 新しい座標を計算（画面座標系なのでY軸を反転）
        new_x = axis_pos[0] + distance * math.cos(angle_rad)
        new_y = axis_pos[1] - distance * math.sin(angle_rad)  # Y軸下向きなので反転
        
        return (new_x, new_y)
    
    def update(self):
        # 1本目の長押し判定
        if self.state == ProtractorState.AXIS_PENDING:
            axis_touch = self.touch.get_touch(self.axis_finger_id)
            if axis_touch:
                if self.touch.update_long_press(axis_touch):
                    self.axis_pos = axis_touch.pos
                    self.state = ProtractorState.AXIS_SET
                    self.sound.speak("軸を設定しました")
                elif axis_touch.distance_moved() > settings.long_press_move_threshold:
                    # 動いたのでリセット
                    axis_touch.state = TouchState.TOUCHING
                    axis_touch.start_time = time.time()
                    axis_touch.beep_count = 0
        
        # 角度探索中
        elif self.state == ProtractorState.ANGLE_EXPLORING:
            angle_touch = self.touch.get_touch(self.angle_finger_id)
            if angle_touch and self.axis_pos:
                # 角度を計算
                raw_angle = self._calculate_angle(self.axis_pos, angle_touch.current_pos)
                rounded_angle = self._round_angle(raw_angle)
                self.current_angle = rounded_angle
                
                # 調整後の位置を計算
                self.adjusted_pos = self._adjust_position(self.axis_pos, angle_touch.current_pos, rounded_angle)
                
                # 角度が変わったら通知
                if rounded_angle != self.last_notified_angle:
                    self.last_notified_angle = rounded_angle
                    self.sound.speak_clock(f"{rounded_angle}度")
                
                # 安定したら長押し判定に移行（定規モードと同様の処理）
                now = time.time()
                stable_duration = now - angle_touch.last_move_time
                if stable_duration > 0.15:  # 0.15秒間大きな動きがなければ安定と判定
                    self.state = ProtractorState.ANGLE_PENDING
                    angle_touch.start_time = now
                    angle_touch.start_pos = angle_touch.current_pos
                    angle_touch.beep_count = 0
        
        # 2本目の長押し判定
        elif self.state == ProtractorState.ANGLE_PENDING:
            angle_touch = self.touch.get_touch(self.angle_finger_id)
            if angle_touch and self.axis_pos:
                if self.touch.update_long_press(angle_touch):
                    # 長押し成功 - 点を作図
                    self._complete_measurement()
                elif angle_touch.distance_moved() > settings.long_press_move_threshold:
                    # 動いたので探索状態に戻る
                    self.state = ProtractorState.ANGLE_EXPLORING
                    angle_touch.state = TouchState.TOUCHING
                    angle_touch.start_time = time.time()
                    angle_touch.beep_count = 0
    
    def _complete_measurement(self):
        """測定点を作図"""
        if self.adjusted_pos and self.axis_pos:
            # ユーザーモードに応じて実線/補助線を決定
            is_solid = True
            if self.get_user_mode:
                is_solid = (self.get_user_mode() == UserMode.TEACHER)
            
            # 測定点を追加
            vertex = self.geometry.add_vertex(
                self.adjusted_pos[0], 
                self.adjusted_pos[1], 
                VertexType.MEASUREMENT,
                is_solid=is_solid
            )
            vertex.name = "測定点"
            
            self.sound.play_success()
            self.sound.speak(f"{int(self.current_angle)}度の測定点を作図しました")
        
        self.reset()
    
    def on_touch_down(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_down(finger_id, x, y)
        
        if self.state == ProtractorState.IDLE:
            self.axis_finger_id = finger_id
            self.state = ProtractorState.AXIS_PENDING
            self.axis_snapped = False
        
        elif self.state == ProtractorState.AXIS_SET:
            self.angle_finger_id = finger_id
            self.state = ProtractorState.ANGLE_EXPLORING
            self.last_notified_angle = -1
            self.angle_snapped = False
        
        # それ以外の状態でのタッチ（スプリットタップ用）は無視
    
    def on_touch_move(self, finger_id: int, x: float, y: float):
        self.touch.on_touch_move(finger_id, x, y)
        
        # スナップされている軸指が大きく動いたらスナップを解除
        if finger_id == self.axis_finger_id and self.axis_snapped:
            axis_touch = self.touch.get_touch(self.axis_finger_id)
            if axis_touch and axis_touch.distance_moved() > settings.long_press_move_threshold:
                self.axis_snapped = False
                # スナップ解除後は現在位置を軸にする
                if self.state == ProtractorState.AXIS_SET:
                    self.axis_pos = axis_touch.current_pos
    
    def on_touch_up(self, finger_id: int, x: float, y: float):
        touch = self.touch.on_touch_up(finger_id)
        
        # 1本目（軸）が離れた場合
        if finger_id == self.axis_finger_id:
            if self.state == ProtractorState.AXIS_PENDING:
                # 長押し前に離れた - リセット
                self.reset()
            elif self.state == ProtractorState.AXIS_SET:
                # 軸設定後、2本目がまだ画面にない状態で1本目が離れた - 失敗
                self.sound.play_failure()
                self.sound.speak("軸が離れました")
                self.reset()
            elif self.state in [ProtractorState.ANGLE_EXPLORING, ProtractorState.ANGLE_PENDING]:
                # 2本目が画面上にある状態で1本目が離れた - OK、フラグを設定
                self.first_finger_released = True
                self.axis_finger_id = None
            return
        
        # 2本目（角度）が離れた場合
        if finger_id == self.angle_finger_id:
            if self.state in [ProtractorState.ANGLE_EXPLORING, ProtractorState.ANGLE_PENDING]:
                if self.first_finger_released:
                    # 1本目が離れた後に2本目が離れた - 失敗
                    self.sound.play_failure()
                    self.sound.speak("測定に失敗しました")
                    self.reset()
                else:
                    # 1本目がまだ画面上にある - 軸設定状態に戻る
                    self.state = ProtractorState.AXIS_SET
                    self.angle_finger_id = None
                    self.adjusted_pos = None
                    self.last_notified_angle = -1
            return
        
        # それ以外の指（スプリットタップ用）が離れた場合 - 軸のスナップのみ
        if touch and self.touch.check_short_press(touch):
            # AXIS_PENDING 状態でのスプリットタップ - 1本目をスナップ
            if self.state == ProtractorState.AXIS_PENDING:
                axis_touch = self.touch.get_touch(self.axis_finger_id)
                if axis_touch and self.touch.try_snap(axis_touch):
                    self.axis_snapped = True
                    # 長押し判定は実際の指の位置を基準にする
                    axis_touch.start_pos = axis_touch.current_pos
                    axis_touch.start_time = time.time()
                    axis_touch.beep_count = 0
            
            # AXIS_SET 状態でのスプリットタップ - 軸をスナップ（2本目がまだない場合）
            elif self.state == ProtractorState.AXIS_SET and self.angle_finger_id is None:
                axis_touch = self.touch.get_touch(self.axis_finger_id)
                if axis_touch and self.touch.try_snap(axis_touch):
                    self.axis_snapped = True
                    self.axis_pos = axis_touch.snapped_pos
    
    def draw(self, screen: pygame.Surface):
        # タッチ位置を表示
        for touch in self.touch.get_all_touches():
            # 軸がスナップされている場合は緑、そうでなければ青
            is_snapped = (touch.finger_id == self.axis_finger_id and self.axis_snapped)
            color = (100, 255, 100) if is_snapped else (100, 100, 255)
            pos = (int(touch.pos[0]), int(touch.pos[1]))
            pygame.draw.circle(screen, color, pos, 15)
        
        # 軸位置を表示
        if self.axis_pos and self.state != ProtractorState.IDLE:
            # スナップされている場合は明るい色
            axis_color = (255, 150, 255) if self.axis_snapped else settings.measurement_point_color
            pygame.draw.circle(screen, axis_color,
                             (int(self.axis_pos[0]), int(self.axis_pos[1])), 12)
        
        # 角度探索中の補助線を表示
        if self.state in [ProtractorState.ANGLE_EXPLORING, ProtractorState.ANGLE_PENDING]:
            if self.axis_pos and self.adjusted_pos:
                # 軸から調整後位置への線
                pygame.draw.line(
                    screen,
                    (150, 150, 200),
                    (int(self.axis_pos[0]), int(self.axis_pos[1])),
                    (int(self.adjusted_pos[0]), int(self.adjusted_pos[1])),
                    2
                )
                # 調整後の位置に点を表示
                pygame.draw.circle(screen, settings.measurement_point_color,
                                 (int(self.adjusted_pos[0]), int(self.adjusted_pos[1])), 8)


# ============================================================================
# メインアプリケーション
# ============================================================================

class DrawingApp:
    """メインアプリケーションクラス"""
    
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("タッチ作図アプリ")
        
        self.screen = pygame.display.set_mode(
            (0, 0), 
            pygame.FULLSCREEN
        )
        
        self.clock = pygame.time.Clock()
        self.running = True
        
        # マネージャー初期化
        self.sound = SoundManager()
        self.geometry = GeometryManager()
        self.touch = TouchManager(self.sound, self.geometry)
        
        # ユーザーモード（起動時は生徒モード）
        self.user_mode = UserMode.STUDENT
        
        # 効果音フィードバック用の状態
        self._last_touched_vertex: Optional[Vertex] = None
        self._last_announced_line: Optional[Line] = None
        self._last_announced_arc: Optional[Arc] = None
        self._current_touching_line: Optional[Line] = None
        self._current_touching_arc: Optional[Arc] = None
        # 複数オブジェクト対応用
        self._current_touching_lines: List[Line] = []
        self._current_touching_arcs: List[Arc] = []
        self._announced_objects: set = set()  # id()で追跡
        
        # モード初期化
        self.modes = {
            0: ExplorationMode(self.sound, self.geometry, self.touch, self._get_user_mode, self._get_current_touching),
            1: RulerMode(self.sound, self.geometry, self.touch, self._get_user_mode),
            2: CompassMode(self.sound, self.geometry, self.touch, self._get_user_mode),
            3: ProtractorMode(self.sound, self.geometry, self.touch, self._get_user_mode),
        }
        self.current_mode_key = 0
        self.current_mode = self.modes[0]
        
        # 前回の状態を読み込み
        self._load_previous_state()
        
        # 起動時はモード名を読み上げない（仕様）
    
    def _get_user_mode(self) -> UserMode:
        """現在のユーザーモードを取得（コールバック用）"""
        return self.user_mode
    
    def _get_current_touching(self) -> Tuple[Optional[Line], Optional[Arc]]:
        """現在触れている線/弧を取得（コールバック用）"""
        return (self._current_touching_line, self._current_touching_arc)
    
    def _load_previous_state(self):
        """前回の状態を読み込み"""
        try:
            self.geometry.load_from_files(SAVE_DIR)
            print("前回の作図データを読み込みました")
        except Exception as e:
            print(f"データ読み込みエラー（初回起動時は正常）: {e}")
    
    def _save_current_state(self):
        """現在の状態を保存"""
        try:
            # 同一ディレクトリに保存（起動時の読み込み用）
            self.geometry.save_to_files(SAVE_DIR)
            
            # logフォルダにも保存（過去ログ用）
            log_dir = os.path.join(SAVE_DIR, "log")
            if not os.path.exists(log_dir):
                os.makedirs(log_dir)
            
            # タイムスタンプ付きフォルダ名を生成（例：20251214_153045）
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_subdir = os.path.join(log_dir, timestamp)
            os.makedirs(log_subdir)
            
            # logフォルダにも保存
            self.geometry.save_to_files(log_subdir)
            
            self.sound.speak("保存しました")
        except Exception as e:
            self.sound.speak("保存に失敗しました")
            print(f"保存エラー: {e}")
    
    def _toggle_user_mode(self):
        """教師/生徒モードを切り替え"""
        if self.user_mode == UserMode.STUDENT:
            self.user_mode = UserMode.TEACHER
            self.sound.speak("教師モード")
        else:
            self.user_mode = UserMode.STUDENT
            self.sound.speak("生徒モード")
    
    def handle_events(self):
        """イベント処理"""
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            
            elif event.type == pygame.KEYDOWN:
                # モード切替キー
                if event.key == pygame.K_KP0 or event.key == pygame.K_0:
                    self._switch_mode(0)  # 探索モード
                elif event.key == pygame.K_KP1 or event.key == pygame.K_1:
                    self._switch_mode(1)  # 定規モード
                elif event.key == pygame.K_KP2 or event.key == pygame.K_2:
                    self._switch_mode(2)  # コンパスモード
                elif event.key == pygame.K_KP3 or event.key == pygame.K_3:
                    self._switch_mode(3)  # 分度器モード
                
                # 教師/生徒モード切替
                elif event.key == pygame.K_m:
                    self._toggle_user_mode()
                
                # 保存（Ctrl+S）
                elif event.key == pygame.K_s and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    self._save_current_state()
                
                elif event.key == pygame.K_ESCAPE:
                    self.running = False
                elif event.key == pygame.K_c:
                    # Cキーでクリア
                    if self.user_mode == UserMode.TEACHER:
                        # 教師モード：すべてを削除
                        self.geometry.clear()
                        self.sound.speak("すべてクリアしました")
                    else:
                        # 生徒モード：補助線・補助点のみを削除
                        self.geometry.clear_auxiliary()
                        self.sound.speak("補助線をクリアしました")
                
                elif event.key == pygame.K_p:
                    # Pキーで中心点作図のON/OFF
                    global DRAW_CENTER_POINT
                    DRAW_CENTER_POINT = not DRAW_CENTER_POINT
                    if DRAW_CENTER_POINT:
                        self.sound.speak("中心点作図オン")
                    else:
                        self.sound.speak("中心点作図オフ")
            
            # タッチイベント
            elif event.type == pygame.FINGERDOWN:
                x = event.x * self.screen.get_width()
                y = event.y * self.screen.get_height()
                self.current_mode.on_touch_down(event.finger_id, x, y)
            
            elif event.type == pygame.FINGERMOTION:
                x = event.x * self.screen.get_width()
                y = event.y * self.screen.get_height()
                self.current_mode.on_touch_move(event.finger_id, x, y)
            
            elif event.type == pygame.FINGERUP:
                x = event.x * self.screen.get_width()
                y = event.y * self.screen.get_height()
                self.current_mode.on_touch_up(event.finger_id, x, y)
            
            # マウスイベント（デバッグ用）
            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    self.current_mode.on_touch_down(0, event.pos[0], event.pos[1])
            
            elif event.type == pygame.MOUSEMOTION:
                if pygame.mouse.get_pressed()[0]:
                    self.current_mode.on_touch_move(0, event.pos[0], event.pos[1])
            
            elif event.type == pygame.MOUSEBUTTONUP:
                if event.button == 1:
                    self.current_mode.on_touch_up(0, event.pos[0], event.pos[1])
            
            elif event.type == pygame.VIDEORESIZE:
                self.screen = pygame.display.set_mode(
                    (event.w, event.h),
                    pygame.RESIZABLE
                )
    
    def _switch_mode(self, mode_key: int):
        """モードを切り替え"""
        if mode_key != self.current_mode_key:
            self.current_mode.reset()
            self.touch.clear()
            self.current_mode_key = mode_key
            self.current_mode = self.modes[mode_key]
            self.current_mode.reset()
            self.sound.speak(self.current_mode.name + "です")
    
    def update(self):
        """状態更新"""
        self.current_mode.update()
        # 全モード共通の効果音・TTSフィードバック
        self._update_touch_feedback()
    
    def _update_touch_feedback(self):
        """タッチ位置に応じた効果音・TTSフィードバック（全モード共通）"""
        touches = self.touch.get_all_touches()
        
        if not touches:
            self.sound.stop_loop()
            # 触れていないときは保留中のTTSもクリア
            self.sound.cancel_pending_tts()
            self._last_touched_vertex = None
            self._last_announced_line = None
            self._last_announced_arc = None
            self._current_touching_line = None
            self._current_touching_arc = None
            self._current_touching_lines = []
            self._current_touching_arcs = []
            self._announced_objects = set()
            return
        
        # 使用するタッチポイントを決定
        # 複数のタッチがある場合、長押し中の指ではなく探索中の指を優先
        touch = touches[0]
        if len(touches) >= 2:
            first_touch = touches[0]
            # 1本目が長押し状態（長押し判定時間を超えている）の場合、2本目を使用
            elapsed = time.time() - first_touch.start_time
            if elapsed >= settings.long_press_duration:
                touch = touches[-1]  # 最後に追加されたタッチ（最新の探索指）
        
        x, y = touch.current_pos
        
        # 頂点チェック（単発音）
        vertex = self.geometry.find_nearest_vertex(x, y, settings.snap_search_radius)
        if vertex and vertex != self._last_touched_vertex:
            self.sound.play_point_sound(vertex.vertex_type)
            self._last_touched_vertex = vertex
            
            # 全モードで点の種類を読み上げ
            type_name = {
                VertexType.ENDPOINT: "端点",
                VertexType.INTERSECTION: "交点",
                VertexType.CENTER: "中心点",
                VertexType.MEASUREMENT: "測定点"
            }.get(vertex.vertex_type, "頂点")
            
            if vertex.name:
                self.sound.speak(f"点{vertex.name}")
            else:
                self.sound.speak(type_name)
        elif not vertex:
            self._last_touched_vertex = None
        
        # 現在触れている全てのオブジェクトを取得
        current_lines = self.geometry.find_all_lines_at(x, y)
        current_arcs = self.geometry.find_all_arcs_at(x, y)
        
        # 必要な効果音のセットを構築
        desired_sounds = set()
        for line in current_lines:
            sound_name = 'line_solid' if line.is_solid else 'line_auxiliary'
            desired_sounds.add(sound_name)
        for arc in current_arcs:
            sound_name = 'arc_solid' if arc.is_solid else 'arc_auxiliary'
            desired_sounds.add(sound_name)
        
        # 効果音を更新（必要な音のみ再生、不要な音は停止）
        self.sound.update_active_loops(desired_sounds)
        
        # 現在触れているオブジェクトのIDセット
        current_object_ids = {id(obj) for obj in current_lines + current_arcs}
        
        # 離れたオブジェクトを検出してTTSキャンセル（読み上げ中に離れた場合）
        previous_object_ids = {id(obj) for obj in self._current_touching_lines + self._current_touching_arcs}
        left_objects = previous_object_ids - current_object_ids
        if left_objects:
            # オブジェクトから離れたのでTTSをキャンセル
            self.sound.cancel_all_tts()
            # 離れたオブジェクトを読み上げ済みから削除
            self._announced_objects -= left_objects
        
        # 状態を更新
        self._current_touching_lines = current_lines
        self._current_touching_arcs = current_arcs
        
        # 後方互換性のため単一オブジェクトも設定
        self._current_touching_line = current_lines[0] if current_lines else None
        self._current_touching_arc = current_arcs[0] if current_arcs else None
        
        # 新しく触れたオブジェクトを順番に読み上げ
        for line in current_lines:
            if id(line) not in self._announced_objects:
                self._announced_objects.add(id(line))
                # 長さを計算
                length_px = line.length()
                length_cm = length_px / settings.distance_unit_px
                
                if line.name:
                    self.sound.speak(f"{line.name} {length_cm:.1f}センチ", interrupt=False)
                else:
                    line_type = "実線" if line.is_solid else "直線"
                    self.sound.speak(f"{line_type} {length_cm:.1f}センチ", interrupt=False)
        
        for arc in current_arcs:
            if id(arc) not in self._announced_objects:
                self._announced_objects.add(id(arc))
                # 半径を計算
                radius_cm = arc.radius / settings.distance_unit_px
                
                if arc.name:
                    self.sound.speak(f"{arc.name} 半径{radius_cm:.1f}センチ", interrupt=False)
                else:
                    if arc.is_full_circle:
                        shape_name = "実円" if arc.is_solid else "円"
                    else:
                        shape_name = "実弧" if arc.is_solid else "弧"
                    self.sound.speak(f"{shape_name} 半径{radius_cm:.1f}センチ", interrupt=False)
    
    def draw(self):
        """描画"""
        self.screen.fill(settings.background_color)
        
        # 確定した図形を描画
        self._draw_shapes()
        
        # 頂点を描画
        self._draw_vertices()
        
        # 現在のモードの描画
        self.current_mode.draw(self.screen)
        
        pygame.display.flip()
    
    def _draw_shapes(self):
        """確定した図形を描画（実線/補助線で色分け）"""
        # 直線
        for line in self.geometry.lines:
            color = settings.solid_line_color if line.is_solid else settings.auxiliary_line_color
            pygame.draw.line(
                self.screen,
                color,
                (int(line.start[0]), int(line.start[1])),
                (int(line.end[0]), int(line.end[1])),
                settings.line_width
            )
        
        # 円弧
        for arc in self.geometry.arcs:
            color = settings.solid_arc_color if arc.is_solid else settings.auxiliary_arc_color
            if arc.is_full_circle:
                pygame.draw.circle(
                    self.screen,
                    color,
                    (int(arc.center[0]), int(arc.center[1])),
                    int(arc.radius),
                    settings.line_width
                )
            else:
                # 弧をポイント列で描画
                self._draw_arc_points(
                    arc.center, arc.radius,
                    arc.start_angle, arc.end_angle,
                    arc.clockwise, color, settings.line_width
                )
    
    def _draw_arc_points(self, center: Tuple[float, float], radius: float,
                         start_angle: float, end_angle: float, clockwise: bool,
                         color: Tuple[int, int, int], width: int):
        """弧をポイント列で描画"""
        # 角度差を計算
        if clockwise:
            angle_diff = end_angle - start_angle
            while angle_diff < 0:
                angle_diff += 2 * math.pi
        else:
            angle_diff = start_angle - end_angle
            while angle_diff < 0:
                angle_diff += 2 * math.pi
        
        # ポイント数を決定
        num_points = max(int(abs(angle_diff) * radius / 5), 10)
        
        points = []
        for i in range(num_points + 1):
            t = i / num_points
            if clockwise:
                angle = start_angle + t * angle_diff
            else:
                angle = start_angle - t * angle_diff
            
            x = center[0] + radius * math.cos(angle)
            y = center[1] + radius * math.sin(angle)
            points.append((int(x), int(y)))
        
        if len(points) >= 2:
            pygame.draw.lines(self.screen, color, False, points, width)
    
    def _draw_vertices(self):
        """頂点を描画"""
        for vertex in self.geometry.vertices:
            color = {
                VertexType.ENDPOINT: settings.endpoint_color,
                VertexType.INTERSECTION: settings.intersection_color,
                VertexType.CENTER: settings.center_color,
                VertexType.MEASUREMENT: settings.measurement_point_color,
            }.get(vertex.vertex_type, (255, 255, 255))
            
            pygame.draw.circle(
                self.screen,
                color,
                (int(vertex.x), int(vertex.y)),
                settings.vertex_radius
            )
    
    def run(self):
        """メインループ"""
        while self.running:
            self.handle_events()
            self.update()
            self.draw()
            self.clock.tick(60)
        
        self.sound.shutdown()
        pygame.quit()


# ============================================================================
# エントリーポイント
# ============================================================================

if __name__ == "__main__":
    app = DrawingApp()
    app.run()

