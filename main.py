# Screen Cat V9.2 - Android / Kivy / Pyjnius
# Keep the PNG and WAV files beside main.py.
# Set the size in PetApp.build and speeds in FloatWindow.__init__.

import math
import os
import random
import time
import traceback

from android.runnable import run_on_ui_thread
from jnius import autoclass, cast, PythonJavaClass, java_method

PythonActivity = autoclass('org.kivy.android.PythonActivity')
Context = autoclass('android.content.Context')
Settings = autoclass('android.provider.Settings')
LayoutParams = autoclass('android.view.WindowManager$LayoutParams')
FrameLayout = autoclass('android.widget.FrameLayout')
FrameParams = autoclass('android.widget.FrameLayout$LayoutParams')
ImageView = autoclass('android.widget.ImageView')
ScaleType = autoclass('android.widget.ImageView$ScaleType')
BitmapFactory = autoclass('android.graphics.BitmapFactory')
Handler = autoclass('android.os.Handler')
Looper = autoclass('android.os.Looper')
Point = autoclass('android.graphics.Point')
MediaPlayer = autoclass('android.media.MediaPlayer')

ASSET_DIR = os.path.dirname(os.path.abspath(__file__))


class PetTick(PythonJavaClass):
    __javainterfaces__ = ['java/lang/Runnable']
    __javacontext__ = 'app'

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    @java_method('()V')
    def run(self):
        self.owner.tick()


class PetTouch(PythonJavaClass):
    __javainterfaces__ = ['android/view/View$OnTouchListener']
    __javacontext__ = 'app'

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.last_tap = None
        self.moved = False

    @java_method('(Landroid/view/View;Landroid/view/MotionEvent;)Z')
    def onTouch(self, view, event):
        pet = self.owner
        action = event.getActionMasked()
        x = event.getRawX()
        y = event.getRawY()

        if pet.menu is not None:
            return True

        if action == 0:
            pet.dragging = True
            self.start_x = x
            self.start_y = y
            self.window_x = pet.x
            self.window_y = pet.y
            self.local_x = event.getX()
            self.local_y = event.getY()
            self.moved = False
            return True

        if action == 2:
            dx = x - self.start_x
            dy = y - self.start_y
            if not self.moved and abs(dx) + abs(dy) > 8 * pet.density:
                self.moved = True
                self.last_tap = None
                pet.begin_hold(self.window_x + dx + self.local_x,
                               self.window_y + dy + self.local_y)
                self.hold_offset_x = self.local_x - pet.grip_x
                self.hold_offset_y = self.local_y - pet.grip_y
            if self.moved:
                pet.x = self.window_x + dx + self.hold_offset_x
                pet.y = self.window_y + dy + self.hold_offset_y
                pet.update_position()
                pet.track_hold(x, time.monotonic())
            return True

        if action in (1, 3):
            pet.dragging = False
            now = time.monotonic()
            if self.moved:
                pet.end_hold(now)
                self.last_tap = None
            elif action == 1:
                if self.last_tap is not None and now - self.last_tap <= pet.double_tap_time:
                    self.last_tap = None
                    pet.show_menu()
                else:
                    self.last_tap = now
            return True

        return True


class MenuTouch(PythonJavaClass):
    __javainterfaces__ = ['android/view/View$OnTouchListener']
    __javacontext__ = 'app'

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.row = None

    @java_method('(Landroid/view/View;Landroid/view/MotionEvent;)Z')
    def onTouch(self, view, event):
        action = event.getActionMasked()
        height = max(1, view.getHeight())
        y = event.getY()
        x = event.getX()
        row = int(y * 3 / height) if 0 <= y < height and 0 <= x < view.getWidth() else None
        if action == 0:
            self.row = row
        elif action == 1:
            if row is not None and row == self.row:
                self.owner.menu_action(row)
            self.row = None
        elif action == 3:
            self.row = None
        return True


class FloatWindow:
    def __init__(self, width=240, height=240, x=100, y=100):
        self.width = width
        self.height = height
        self.window_width = width
        self.window_height = height
        self.x = float(x)
        self.y = float(y)
        self.walk_speed = 45
        self.run_speed = 150
        self.sound_min = 10
        self.sound_max = 25
        self.double_tap_time = 0.4
        self.volume = 0.45
        self.walk_fps = 12
        self.run_fps = 40
        self.shake_fps = 8
        self.groom_fps = 6
        self.lie_transition = 1.2
        self.tick_ms = 16
        self.max_walk_angle = 15
        self.max_run_angle = 10
        self.wrap_edges = True
        self.max_swing = 24
        self.swing_stiffness = 75.0
        self.swing_damping = 8.0
        self.swing_angle = 0.0
        self.swing_velocity = 0.0
        self.hold_speed = 0.0
        self.hold_last_x = None
        self.hold_last_time = 0.0
        self.held_scale = 1.45
        self.drop_distance = 0.85
        self.drop_gravity = 4.8
        self.landing_pause = 0.14
        self.rise_duration = 0.65
        self.stand_pause = 0.45
        self.drop_velocity = 0.0
        self.drop_target = 0.0
        self.landing_elapsed = 0.0
        self.grip_x = 0.0
        self.grip_y = 0.0
        self.muted = False
        self.menu = None
        self.menu_images = {}
        self.last_position = None
        self.idle_min = 5
        self.idle_max = 10
        self.idle_weights = [2, 4, 3]
        self.idle_started = 0.0
        self.frames = {}
        self.frame_time = 0.0
        self.current_frame = None
        self.facing = 1
        self.asset_dir = None
        self.visible = False
        self.dragging = False
        self.players = {}
        self.mode = 'rest'
        self.vx = 0.0
        self.vy = 0.0
        self.root = None
        self.status = print
        self.on_visible = None
        self.waiting_permission = False
        self.stage = "Starting"

    def report(self, message):
        print(message)
        self.status(message)

    @run_on_ui_thread
    def show(self):
        if self.visible:
            self.report("Cat is already visible")
            return
        try:
            self.create_window()
        except Exception as exc:
            traceback.print_exc()
            if not self.visible and self.asset_dir is not None:
                self.asset_dir = None
                self.frames.clear()
            self.report(f"{self.stage}: {type(exc).__name__}: {exc}")

    def create_window(self):
        if self.visible:
            return

        self.stage = "Activity"
        self.activity = PythonActivity.mActivity
        self.stage = "Overlay permission"
        if not Settings.canDrawOverlays(self.activity):
            self.waiting_permission = True
            self.report("Allow display over other apps, then return to the app.")
            Intent = autoclass('android.content.Intent')
            Uri = autoclass('android.net.Uri')
            intent = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                            Uri.parse('package:' + self.activity.getPackageName()))
            self.activity.startActivity(intent)
            return

        self.waiting_permission = False
        self.stage = "WindowManager"
        self.wm = cast("android.view.WindowManager",
                       self.activity.getSystemService("window"))
        self.density = self.activity.getResources().getDisplayMetrics().density
        self.dragging = False
        self.stage = "Layout"

        self.window_width = self.width
        self.window_height = self.height
        self.params = LayoutParams(self.window_width, self.window_height, 2038,
                                   8 | (512 if self.wrap_edges else 0), -3)
        self.params.gravity = 51
        self.root = FrameLayout(self.activity)
        self.root.setBackgroundColor(0)
        self.cat = ImageView(self.activity)
        self.cat.setScaleType(ScaleType.FIT_CENTER)
        self.stage = "Image assets"
        self.asset_dir = ASSET_DIR
        for name, count in (('rest', 1), ('held', 1), ('walk', 8), ('run', 24),
                            ('shake', 11), ('groom', 16), ('lie', 13)):
            images = []
            for i in range(count):
                filename = name + '.png' if name in ('rest', 'held') else f'{name}{i:02}.png'
                bitmap = BitmapFactory.decodeFile(os.path.join(self.asset_dir, filename))
                if bitmap is None:
                    raise RuntimeError('Cannot decode ' + filename)
                images.append(bitmap)
            self.frames[name] = images
        for name in ('menu_sound', 'menu_muted'):
            bitmap = BitmapFactory.decodeFile(os.path.join(self.asset_dir, name + '.png'))
            if bitmap is None:
                raise RuntimeError('Cannot decode ' + name + '.png')
            self.menu_images[name] = bitmap
        self.current_frame = None
        self.draw_frame('rest', 0)
        self.root.addView(self.cat, FrameParams(-1, -1))

        self.stage = "Screen bounds"
        self.refresh_bounds()
        self.clamp_position()
        self.params.x = int(self.x)
        self.params.y = int(self.y)
        self.stage = "Add overlay"
        self.wm.addView(self.root, self.params)
        self.last_position = (self.params.x, self.params.y)
        self.visible = True
        self.report("Cat is visible")

        warnings = []
        self.stage = "Touch listeners"
        try:
            self.touch = PetTouch(self)
            self.cat.setOnTouchListener(self.touch)
        except Exception as exc:
            warnings.append('Touch: ' + str(exc))
            traceback.print_exc()

        self.stage = "Animation handler"
        self.handler = Handler(Looper.getMainLooper())
        self.runner = PetTick(self)

        now = time.monotonic()
        self.last_tick = now
        self.next_bounds = now + 0.25
        self.start_idle(now, duration=4)
        self.next_sound = now + random.uniform(4, 8)
        self.first_sound = True
        self.handler.post(self.runner)
        self.stage = "Audio"
        for name in ("meow", "purr"):
            self.load_sound(name)
        message = "Cat is visible - sounds: " + str(len(self.players))
        if warnings:
            message += "\n" + "\n".join(warnings)
        self.report(message)
        if self.on_visible is not None:
            self.on_visible()

    def refresh_bounds(self):
        old_x = getattr(self, 'max_x', None)
        old_y = getattr(self, 'max_y', None)
        try:
            manager = self.activity.getApplicationContext().getSystemService('display')
            display = cast('android.hardware.display.DisplayManager', manager).getDisplay(0)
            if display is None:
                display = self.wm.getDefaultDisplay()
            real = Point()
            display.getRealSize(real)
            usable = Point()
            display.getSize(usable)
            width, height = real.x, real.y
            if (usable.x > 0 and usable.y > 0
                    and usable.x <= width and usable.y <= height
                    and (usable.x >= usable.y) == (width >= height)):
                width, height = usable.x, usable.y
        except Exception:
            point = Point()
            self.wm.getDefaultDisplay().getSize(point)
            width, height = point.x, point.y

        self.orientation = 'landscape' if width > height else 'portrait'
        self.screen_width = width
        self.screen_height = height
        self.max_x = max(0, width - self.window_width)
        self.max_y = max(0, height - self.window_height)

        if old_x is not None and old_y is not None:
            if (old_x, old_y) != (self.max_x, self.max_y):
                if not self.dragging:
                    self.x = self.x / old_x * self.max_x if old_x else self.max_x / 2
                    self.y = self.y / old_y * self.max_y if old_y else self.max_y / 2
                self.clamp_position()

    def clamp_position(self):
        self.x = max(0.0, min(self.x, self.max_x))
        self.y = max(0.0, min(self.y, self.max_y))

    def wrap_position(self):
        # Wrap the whole image after it leaves the screen, not its leading edge.
        self.x = (self.x + self.window_width) % (self.screen_width + self.window_width) - self.window_width
        self.y = (self.y + self.window_height) % (self.screen_height + self.window_height) - self.window_height

    def crossing_edge(self):
        return (self.x < 0 or self.x > self.max_x or
                self.y < 0 or self.y > self.max_y)

    def update_position(self, allow_wrap=False):
        if allow_wrap and self.wrap_edges:
            self.wrap_position()
        else:
            self.clamp_position()
        position = (round(self.x), round(self.y))
        if position != self.last_position:
            self.params.x, self.params.y = position
            self.wm.updateViewLayout(self.root, self.params)
            self.last_position = position

    def resize_window(self, width, height, x, y):
        self.window_width = min(self.screen_width, max(1, round(width)))
        self.window_height = min(self.screen_height, max(1, round(height)))
        self.max_x = max(0, self.screen_width - self.window_width)
        self.max_y = max(0, self.screen_height - self.window_height)
        self.x, self.y = x, y
        self.clamp_position()
        self.params.width = self.window_width
        self.params.height = self.window_height
        self.params.x, self.params.y = round(self.x), round(self.y)
        self.wm.updateViewLayout(self.root, self.params)
        self.last_position = (self.params.x, self.params.y)

    def menu_position(self):
        screen_w = self.screen_width
        screen_h = self.screen_height
        width = min(screen_w, max(1, round(220 * self.density)))
        height = min(screen_h, max(1, round(150 * self.density)))
        gap = round(8 * self.density)
        x = self.x + self.width + gap
        if x + width > screen_w:
            x = self.x - width - gap
        y = self.y + (self.height - height) / 2
        if x < 0:
            x = self.x + (self.width - width) / 2
            y = self.y + self.height + gap
            if y + height > screen_h:
                y = self.y - height - gap
        return width, height, round(max(0, min(x, screen_w - width))), round(max(0, min(y, screen_h - height)))

    def show_menu(self):
        if not self.visible or self.menu is not None:
            return
        try:
            self.dragging = False
            if self.mode in ('held', 'drop', 'landing'):
                if self.mode != 'landing':
                    self.begin_landing()
                self.start_idle(time.monotonic(), action='groom', duration=3)
                self.animate_idle(time.monotonic())
            self.menu_started = time.monotonic()
            width, height, x, y = self.menu_position()
            params = LayoutParams(width, height, 2038, 8, -3)
            params.gravity = 51
            params.x, params.y = x, y
            menu = ImageView(self.activity)
            menu.setScaleType(ScaleType.FIT_XY)
            menu.setImageBitmap(self.menu_images['menu_muted' if self.muted else 'menu_sound'])
            listener = MenuTouch(self)
            menu.setOnTouchListener(listener)
            self.wm.addView(menu, params)
            self.menu = menu
            self.menu_params = params
            self.menu_touch = listener
        except Exception as exc:
            traceback.print_exc()
            self.report('Menu: ' + str(exc))

    def reposition_menu(self):
        if self.menu is None:
            return
        w, h, x, y = self.menu_position()
        self.menu_params.width, self.menu_params.height = w, h
        self.menu_params.x, self.menu_params.y = x, y
        self.wm.updateViewLayout(self.menu, self.menu_params)

    def dismiss_menu(self, resume=True):
        if self.menu is None:
            return
        try:
            self.wm.removeView(self.menu)
        finally:
            self.menu = None
            self.menu_touch = None
            if resume:
                now = time.monotonic()
                paused = max(0.0, now - self.menu_started)
                self.idle_started += paused
                self.next_mode += paused
                self.last_tick = now
                self.next_sound = now + random.uniform(self.sound_min, self.sound_max)

    def menu_action(self, row):
        if row == 0:
            self.muted = not self.muted
            if self.muted:
                for player in self.players.values():
                    try:
                        if player.isPlaying():
                            player.pause()
                    except Exception as exc:
                        print('Mute:', exc)
            self.next_sound = time.monotonic() + random.uniform(self.sound_min, self.sound_max)
            self.dismiss_menu()
        elif row == 1:
            self.close(True)
        elif row == 2:
            self.dismiss_menu()

    def start_idle(self, now, action=None, duration=None):
        if action is None:
            if self.mode == 'lie':
                action = random.choices(['shake', 'groom'],
                                        weights=self.idle_weights[:2], k=1)[0]
            else:
                action = random.choices(['shake', 'groom', 'lie'],
                                        weights=self.idle_weights, k=1)[0]
        self.mode = action
        self.vx = 0.0
        self.vy = 0.0
        self.frame_time = 0.0
        self.idle_started = now
        if duration is None:
            duration = random.uniform(self.idle_min, self.idle_max)
        if action == 'groom':
            cycle = len(self.frames['groom']) / self.groom_fps
            duration = max(cycle, math.ceil(duration / cycle) * cycle)
        self.next_mode = now + duration

    def choose_mode(self, now):
        next_mode = random.choice(['rest', 'rest', 'walk', 'walk', 'run'])
        if next_mode == 'rest':
            self.start_idle(now)
            return
        self.mode = next_mode
        self.frame_time = 0.0
        speed = self.walk_speed if self.mode == 'walk' else self.run_speed
        limit = self.max_walk_angle if self.mode == 'walk' else self.max_run_angle
        angle = math.radians(random.uniform(-limit, limit))
        direction = random.choice([-1, 1])
        self.vx = direction * math.cos(angle) * speed * self.density
        self.vy = math.sin(angle) * speed * self.density if self.max_x > 0 else 0.0
        self.next_mode = now + random.uniform(2, 5)

    def begin_hold(self, anchor_x, anchor_y):
        self.mode = 'held'
        self.vx = self.vy = 0.0
        self.swing_angle = self.swing_velocity = self.hold_speed = 0.0
        self.hold_last_x = None
        self.hold_last_time = time.monotonic()
        scale = min(self.held_scale, self.screen_width / self.width,
                    self.screen_height / self.height)
        width = max(1, round(self.width * scale))
        height = max(1, round(self.height * scale))
        self.grip_x = width * 0.48
        self.grip_y = height * 0.32
        self.resize_window(width, height, anchor_x - self.grip_x,
                           anchor_y - self.grip_y)
        self.draw_frame('held', 0)
        self.cat.setRotation(0.0)
        self.cat.setPivotX(float(self.grip_x))
        self.cat.setPivotY(float(self.grip_y))

    def track_hold(self, x, now):
        if self.hold_last_x is not None:
            dt = max(0.008, now - self.hold_last_time)
            speed = (x - self.hold_last_x) / dt / max(1.0, self.density)
            speed = max(-1800.0, min(1800.0, speed))
            self.hold_speed = 0.35 * self.hold_speed + 0.65 * speed
        self.hold_last_x = x
        self.hold_last_time = now

    def end_hold(self, now):
        self.mode = 'drop'
        self.drop_velocity = 0.0
        self.drop_target = min(self.max_y, self.y + self.height * self.drop_distance)
        self.hold_speed = 0.0
        self.hold_last_x = None
        self.last_tick = now

    def animate_drop(self, dt):
        target = max(self.y, min(self.max_y, self.drop_target))
        gravity = self.height * self.drop_gravity
        self.y += self.drop_velocity * dt + 0.5 * gravity * dt * dt
        self.drop_velocity += gravity * dt
        self.swing_angle *= math.exp(-9.0 * dt)
        self.cat.setRotation(float(self.swing_angle))
        if self.y >= target:
            self.y = target
            self.begin_landing()
        else:
            self.update_position()

    def begin_landing(self):
        center = self.x + self.window_width * 0.5
        # Align the normal sprite's paw baseline with the hanging paws.
        feet = self.y + self.window_height * (250.0 / 320.0)
        self.cat.setRotation(0.0)
        self.resize_window(self.width, self.height,
                           center - self.width * 0.5,
                           feet - self.height * (291.0 / 320.0))
        self.mode = 'landing'
        self.landing_elapsed = 0.0
        self.swing_angle = self.swing_velocity = 0.0
        self.draw_frame('lie', 6)

    def animate_landing(self, now, dt):
        self.landing_elapsed += dt
        elapsed = self.landing_elapsed
        if elapsed < self.landing_pause:
            self.draw_frame('lie', 6)
        elif elapsed < self.landing_pause + self.rise_duration:
            progress = (elapsed - self.landing_pause) / self.rise_duration
            progress = progress * progress * (3.0 - 2.0 * progress)
            self.draw_frame('lie', max(0, round(6 * (1.0 - progress))))
        elif elapsed < self.landing_pause + self.rise_duration + self.stand_pause:
            self.draw_frame('walk', 0)
        else:
            self.choose_mode(now)
            if self.mode in ('walk', 'run'):
                self.facing = 1 if self.vx >= 0 else -1
                self.draw_frame(self.mode, 0)
            else:
                self.animate_idle(now)

    def animate_hold(self, now, dt):
        if not self.dragging or now - self.hold_last_time > 0.08:
            self.hold_speed *= math.exp(-10.0 * dt)
        target = max(-self.max_swing, min(self.max_swing, self.hold_speed * 0.035))
        # Integrate in small steps to keep the damped spring stable.
        steps = max(1, math.ceil(dt / 0.012))
        step = dt / steps
        for _ in range(steps):
            acceleration = self.swing_stiffness * (target - self.swing_angle) - self.swing_damping * self.swing_velocity
            self.swing_velocity += acceleration * step
            self.swing_angle += self.swing_velocity * step
            if abs(self.swing_angle) > self.max_swing:
                self.swing_angle = math.copysign(self.max_swing, self.swing_angle)
                self.swing_velocity = 0.0
        self.cat.setRotation(float(self.swing_angle))

    def tick(self):
        if not self.visible:
            return
        now = time.monotonic()
        dt = min(now - self.last_tick, 0.1)
        self.last_tick = now
        try:
            if now >= self.next_bounds:
                old_bounds = (self.max_x, self.max_y)
                self.refresh_bounds()
                self.next_bounds = now + 0.25
                if old_bounds != (self.max_x, self.max_y):
                    self.update_position()
                    self.reposition_menu()

            if self.menu is not None:
                self.handler.postDelayed(self.runner, 50)
                return

            if self.mode == 'held':
                self.animate_hold(now, dt)
            elif self.mode == 'drop':
                if not self.dragging:
                    self.animate_drop(dt)
            elif self.mode == 'landing':
                if not self.dragging:
                    self.animate_landing(now, dt)
            elif not self.dragging:
                crossing = (self.wrap_edges and self.mode in ('walk', 'run')
                            and self.crossing_edge())
                if now >= self.next_mode and not crossing:
                    self.choose_mode(now)
                elif crossing and now >= self.next_mode:
                    # Keep walking until the image is back inside the display.
                    # Avoid an almost-zero vertical speed leaving it half hidden.
                    if self.y < 0 or self.y > self.max_y:
                        limit = self.max_run_angle if self.mode == 'run' else self.max_walk_angle
                        max_vy = abs(self.vx) * math.tan(math.radians(limit))
                        if self.max_y > 0 and 0 < abs(self.vy) < max_vy * 0.5:
                            self.vy = math.copysign(max_vy * 0.5, self.vy)

                if self.mode in ('walk', 'run'):
                    if self.max_x <= 0:
                        self.vy = 0.0
                    if self.max_x > 0:
                        self.x += self.vx * dt
                    else:
                        self.x = 0.0
                    if self.max_y > 0:
                        self.y += self.vy * dt
                    else:
                        self.y = 0.0
                    if not self.wrap_edges:
                        if self.max_x > 0 and (self.x < 0 or self.x > self.max_x):
                            self.vx = -self.vx
                        if self.max_y > 0 and (self.y < 0 or self.y > self.max_y):
                            self.vy = -self.vy
                    self.update_position(allow_wrap=True)

                    fps = self.run_fps if self.mode == 'run' else self.walk_fps
                    self.frame_time += dt
                    frame = int(self.frame_time * fps) % len(self.frames[self.mode])
                    if self.vx != 0:
                        self.facing = 1 if self.vx > 0 else -1
                    self.draw_frame(self.mode, frame)
                else:
                    self.animate_idle(now)

            if not self.muted and now >= self.next_sound:
                sound = 'meow' if self.first_sound else random.choice(['meow', 'meow', 'purr'])
                self.first_sound = False
                self.play(sound)
                self.next_sound = now + random.uniform(self.sound_min, self.sound_max)

        except Exception as exc:
            traceback.print_exc()
            self.report(f"Animation: {type(exc).__name__}: {exc}")
            return

        if self.visible:
            self.handler.postDelayed(self.runner, max(1, self.tick_ms - int((time.monotonic() - now) * 1000)))

    def animate_idle(self, now):
        elapsed = max(0.0, now - self.idle_started)
        remaining = max(0.0, self.next_mode - now)
        if self.mode in ('shake', 'groom'):
            fps = self.shake_fps if self.mode == 'shake' else self.groom_fps
            index = int(elapsed * fps) % len(self.frames[self.mode])
            self.draw_frame(self.mode, index)
        elif self.mode == 'lie':
            last = len(self.frames['lie']) - 1
            progress = min(1.0, elapsed / self.lie_transition, remaining / self.lie_transition)
            index = min(last, max(0, round(progress * last)))
            self.draw_frame('lie', index)
            if index == last:
                scale = 1.0 + 0.015 * math.sin(elapsed * math.tau / 2.4)
                self.cat.setPivotY(float(self.cat.getHeight()) * 291.0 / 320.0)
                self.cat.setScaleY(float(scale))
        else:
            self.draw_frame('rest', 0)

    def draw_frame(self, mode, index):
        direction = 1 if mode in ('rest', 'held') else self.facing
        key = (mode, index, direction)
        if key != self.current_frame:
            self.cat.setImageBitmap(self.frames[mode][index])
            if mode != 'held':
                self.cat.setRotation(0.0)
                self.cat.setPivotX(float(self.window_width) / 2.0)
                self.cat.setPivotY(float(self.window_height) / 2.0)
            self.cat.setScaleX(float(direction))
            self.cat.setScaleY(1.0)
            self.current_frame = key

    def load_sound(self, name):
        for ext in ('.ogg', '.mp3', '.wav'):
            path = os.path.join(self.asset_dir, name + ext)
            if not os.path.isfile(path):
                continue
            player = None
            try:
                player = MediaPlayer()
                player.setDataSource(path)
                player.prepare()
                player.setVolume(float(self.volume), float(self.volume))
                self.players[name] = player
                return
            except Exception as exc:
                print('Sound error:', exc)
                if player is not None:
                    player.release()

    def play(self, name):
        if self.muted:
            return
        player = self.players.get(name)
        if player is None:
            return
        try:
            for other in self.players.values():
                if other.isPlaying():
                    other.pause()
            player.seekTo(0)
            player.start()
        except Exception as exc:
            print('Playback error:', exc)

    @run_on_ui_thread
    def close(self, exit_app=False):
        if not self.visible:
            return
        self.visible = False
        try:
            try:
                self.dismiss_menu(False)
            except Exception as exc:
                print("Menu close error:", exc)
            if hasattr(self, "handler") and hasattr(self, "runner"):
                try:
                    self.handler.removeCallbacks(self.runner)
                except Exception as exc:
                    print('Handler close error:', exc)
            for player in self.players.values():
                try:
                    player.release()
                except Exception as exc:
                    print('Audio close error:', exc)
            self.players.clear()
            try:
                self.wm.removeView(self.root)
            except Exception as exc:
                print('Close error:', exc)
            self.root = None
            self.frames.clear()
            self.menu_images.clear()
            self.cat = None
            if self.asset_dir is not None:
                self.asset_dir = None
        finally:
            if exit_app:
                self.activity.finishAndRemoveTask()


from kivy.app import App
from kivy.clock import Clock
from kivy.uix.label import Label
from android.runnable import run_on_ui_thread


class PetApp(App):
    def build(self):
        self.pet = FloatWindow(240, 240, 100, 100)
        self.pet.status = self.show_status
        self.pet.on_visible = self.hide_main
        self.status = Label(text='Starting cat...')
        self.status.bind(size=lambda obj, size: setattr(obj, 'text_size', size))
        return self.status

    def show_status(self, message):
        Clock.schedule_once(lambda dt: setattr(self.status, 'text', str(message)), 0)

    def on_start(self):
        Clock.schedule_once(lambda dt: self.pet.show(), 0.1)

    @run_on_ui_thread
    def hide_main(self):
        try:
            moved = PythonActivity.mActivity.moveTaskToBack(True)
            if not moved:
                self.show_status('Cat is visible. Press Home to hide this screen.')
        except Exception as exc:
            self.show_status('Cat is visible. Press Home: ' + str(exc))

    def on_pause(self):
        return True

    def on_resume(self):
        if self.pet.waiting_permission:
            self.retry_permission()

    @run_on_ui_thread
    def retry_permission(self):
        if Settings.canDrawOverlays(PythonActivity.mActivity):
            self.pet.show()
        else:
            self.show_status('Overlay permission is required. Grant it and restart.')

    def on_stop(self):
        self.pet.close()


if __name__ == "__main__":
    PetApp().run()
