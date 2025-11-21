# app.py
from flask import Flask, jsonify, request, render_template, redirect, url_for, flash
from flask_socketio import SocketIO
from time import time
from uuid import uuid4
from hashlib import sha256
import json
from urllib.parse import urlparse
import requests

app = Flask(__name__)
app.secret_key = 'cambiame_por_una_clave_segura'
socketio = SocketIO(app, cors_allowed_origins="*")

# ======================
# CLASE BLOCKCHAIN
# ======================
class Blockchain:
    def __init__(self):
        self.chain = []
        self.current_transactions = []
        self.nodes = set()
        # Bloque génesis determinista
        self.new_block(proof=100, previous_hash='1', timestamp=0)

    def register_node(self, address):
        parsed = urlparse(address)
        if parsed.netloc:
            self.nodes.add(parsed.netloc)
        elif parsed.path:
            self.nodes.add(parsed.path)
        else:
            raise ValueError('Dirección de nodo inválida')

    def new_transaction(self, sender, recipient, amount, broadcast=True, tx_id=None):
        if tx_id is None:
            tx_id = str(uuid4())
        if tx_id in [tx['id'] for tx in self.current_transactions]:
            return self.last_block_index() + 1

        transaction = {'id': tx_id, 'sender': sender, 'recipient': recipient, 'amount': amount}
        self.current_transactions.append(transaction)
        index = self.last_block_index()

        # Emitir evento a clientes conectados
        socketio.emit('new_transaction', {'transactions': self.current_transactions})

        if broadcast:
            for node in self.nodes:
                try:
                    requests.post(f'http://{node}/transactions/new_api', json={
                        'sender': sender,
                        'recipient': recipient,
                        'amount': amount,
                        'id': tx_id
                    }, timeout=0.5)
                except requests.exceptions.RequestException:
                    continue
        return index

    def new_block(self, proof, previous_hash=None, timestamp=None):
        previous_hash = previous_hash or (self.hash(self.last_block) if self.last_block else '1')
        block_timestamp = timestamp if timestamp is not None else time()
        block_transactions = [tx.copy() for tx in self.current_transactions]

        block = {
            'index': len(self.chain) + 1,
            'timestamp': block_timestamp,
            'transactions': block_transactions,
            'proof': proof,
            'previous_hash': previous_hash,
        }

        # Si hay una transacción de recompensa, agregamos el minero
        miner_tx = next((tx for tx in block_transactions if tx['sender'] == '0'), None)
        if miner_tx:
            block['miner'] = miner_tx['recipient']

        self.current_transactions = []
        self.chain.append(block)

        # Emitir eventos a clientes conectados
        socketio.emit('new_block', {'block': block})
        socketio.emit('new_transaction', {'transactions': self.current_transactions})

        return block

    @property
    def last_block(self):
        return self.chain[-1] if self.chain else None

    def last_block_index(self):
        return self.last_block['index'] if self.last_block else 0

    @staticmethod
    def hash(block):
        block_string = json.dumps(block, sort_keys=True).encode()
        return sha256(block_string).hexdigest()

    def proof_of_work(self, last_proof, last_hash):
        proof = 0
        while not self.valid_proof(last_proof, proof, last_hash):
            proof += 1
        return proof

    @staticmethod
    def valid_proof(last_proof, proof, last_hash):
        guess = f'{last_proof}{proof}{last_hash}'.encode()
        guess_hash = sha256(guess).hexdigest()
        return guess_hash[:4] == "0000"

    def valid_chain(self, chain):
        if not chain:
            return False
        last_block = chain[0]
        current_index = 1
        while current_index < len(chain):
            block = chain[current_index]
            if block['previous_hash'] != self.hash(last_block):
                return False
            if not self.valid_proof(last_block['proof'], block['proof'], self.hash(last_block)):
                return False
            last_block = block
            current_index += 1
        return True

    def resolve_conflicts(self):
        new_chain = None
        max_length = len(self.chain)
        for node in self.nodes:
            try:
                resp = requests.get(f'http://{node}/chain', timeout=1)
                if resp.status_code == 200:
                    data = resp.json()
                    length = data['length']
                    chain = data['chain']
                    if length > max_length and self.valid_chain(chain):
                        max_length = length
                        new_chain = chain
            except requests.exceptions.RequestException:
                continue
        if new_chain:
            self.chain = new_chain
            self.current_transactions = []
            socketio.emit('new_block', {'block': self.last_block})
            socketio.emit('new_transaction', {'transactions': self.current_transactions})
            return True
        return False

# ======================
# Instancia del nodo
# ======================
blockchain = Blockchain()
node_identifier = str(uuid4()).replace('-', '')

def sync_with_network():
    if blockchain.nodes:
        blockchain.resolve_conflicts()

# ======================
# RUTAS WEB
# ======================
@app.route('/')
def index():
    return render_template(
        'index.html',
        chain=blockchain.chain,
        transactions=blockchain.current_transactions,
        node_id=node_identifier,
        nodes=sorted(blockchain.nodes)
    )

@app.route('/mine', methods=['GET'])
def mine():
    blockchain.resolve_conflicts()

    last_block = blockchain.last_block
    last_hash = blockchain.hash(last_block)
    last_proof = last_block['proof']

    proof = blockchain.proof_of_work(last_proof, last_hash)

    reward_tx = {'id': str(uuid4()), 'sender': '0', 'recipient': node_identifier, 'amount': 1}
    blockchain.current_transactions.append(reward_tx)

    block = blockchain.new_block(proof, previous_hash=last_hash)
    # Asignar explícitamente el minero
    block['miner'] = node_identifier

    # Propagar bloque a otros nodos
    for node in blockchain.nodes:
        try:
            requests.post(f'http://{node}/blocks/receive_api', json={'block': block}, timeout=1)
        except requests.exceptions.RequestException:
            continue

    flash(f'Bloque minado: índice {block["index"]}', 'success')
    return redirect(url_for('index'))

@app.route('/transactions/new', methods=['POST'])
def new_transaction():
    values = request.form or request.get_json()
    required = ['sender', 'recipient', 'amount']
    if not values or not all(k in values for k in required):
        flash('Faltan datos para la transacción', 'warning')
        return redirect(url_for('index'))

    tx_id = values.get('id') or None
    broadcast = tx_id is None

    index = blockchain.new_transaction(
        sender=values['sender'],
        recipient=values['recipient'],
        amount=float(values['amount']),
        broadcast=broadcast,
        tx_id=tx_id
    )

    flash(f'Transacción añadida al bloque {index}', 'success')
    return redirect(url_for('index'))

@app.route('/nodes/register', methods=['POST'])
def register_nodes():
    values = request.form or request.get_json()
    if not values:
        return jsonify({'message': 'No hay datos'}), 400
    nodes = values.get('nodes')
    if not nodes:
        return jsonify({'message': 'Se necesita una lista de nodos'}), 400
    for node in nodes.split(','):
        try:
            blockchain.register_node(node.strip())
        except ValueError:
            continue
    blockchain.resolve_conflicts()
    flash('Nodos registrados y sincronizados: ' + ', '.join(sorted(blockchain.nodes)), 'success')
    return redirect(url_for('index'))

@app.route('/nodes', methods=['GET'])
def nodes():
    return jsonify({'nodes': list(blockchain.nodes), 'total': len(blockchain.nodes)})

@app.route('/nodes/resolve', methods=['GET'])
def consensus():
    replaced = blockchain.resolve_conflicts()
    if replaced:
        flash('Nuestra chain fue reemplazada por la más larga encontrada', 'success')
    else:
        flash('Nuestra chain es la más larga. No se reemplazó.', 'info')
    return redirect(url_for('index'))

@app.route('/chain', methods=['GET'])
def full_chain():
    return jsonify({'chain': blockchain.chain, 'length': len(blockchain.chain)})

# ======================
# API NODOS
# ======================
@app.route('/transactions/new_api', methods=['POST'])
def new_transaction_api():
    values = request.get_json()
    if not values or not all(k in values for k in ['sender', 'recipient', 'amount']):
        return jsonify({'message': 'Faltan datos'}), 400

    index = blockchain.new_transaction(
        sender=values['sender'],
        recipient=values['recipient'],
        amount=float(values['amount']),
        broadcast=False,
        tx_id=values.get('id')
    )
    return jsonify({'message': f'Transacción añadida al bloque {index}'}), 201

@app.route('/blocks/receive_api', methods=['POST'])
def receive_block_api():
    values = request.get_json()
    block = values.get('block')
    if not block:
        return jsonify({'message': 'No hay bloque'}), 400

    last_block = blockchain.last_block
    if block['previous_hash'] != blockchain.hash(last_block):
        replaced = blockchain.resolve_conflicts()
        if replaced:
            return jsonify({'message': 'Chain reemplazada por conflicto'}), 200
        return jsonify({
            'message': 'Bloque rechazado: hash anterior no coincide',
            'prev_hash_recibido': block['previous_hash'],
            'prev_hash_local': blockchain.hash(last_block)
        }), 400

    if not blockchain.valid_proof(last_block['proof'], block['proof'], blockchain.hash(last_block)):
        return jsonify({'message': 'Bloque rechazado: proof inválido'}), 400

    blockchain.chain.append(block)
    block_tx_ids = [tx['id'] for tx in block['transactions']]
    blockchain.current_transactions = [
        tx for tx in blockchain.current_transactions if tx['id'] not in block_tx_ids
    ]

    # Emitir eventos a clientes
    socketio.emit('new_block', {'block': block})
    socketio.emit('new_transaction', {'transactions': blockchain.current_transactions})

    return jsonify({'message': 'Bloque añadido correctamente'}), 200

@app.route('/api/transactions', methods=['GET'])
def api_transactions():
    return jsonify(blockchain.current_transactions)

# ======================
# EJECUTAR SERVIDOR
# ======================
if __name__ == '__main__':
    import sys
    port = 5001
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    sync_with_network()
    socketio.run(app, host='127.0.0.1', port=port, debug=True)
